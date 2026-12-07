"""Internal HTTP service. Requires backend-issued run credentials and service auth."""
import os, json, hmac, asyncio, logging, time
from dataclasses import asdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.request import Request, urlopen
from harness import Harness, Scope, report_audit
from openai_model import model_from_env

class BackendHTTP:
    def __init__(self,url,key): self.url=url.rstrip('/'); self.key=key
    def request(self,path,scope,**payload):
        data=json.dumps({'scope':{k:v for k,v in asdict(scope).items() if k!='credential'},**payload}).encode()
        req=Request(self.url+'/internal/agent/'+path,data,{'Content-Type':'application/json','Authorization':'Bearer '+scope.credential,'X-Service-Key':self.key})
        with urlopen(req,timeout=5) as r:
            raw=r.read(131073)
        if len(raw)>131072: raise ValueError('backend response limit')
        return json.loads(raw)
    def authorize(self,s): return self.request('authorize',s)
    def history(self,s): return self.request('history',s)['events']
    def context(self,s,m): return self.request('context',s,buyer_message=m)
    def append_history(self,s,e): self.request('history/append',s,events=e)
    def audit(self,s,e): self.request('audit',s,event=e)
    def escalate_only(self,s): self.request('escalate-only',s)
    def validate_reply(self,s,t): return self.request('validate-reply',s,text=t)['text']

class MCPDispatcher:
    def __init__(self,url,key): self.url=url; self.key=key
    def call(self,scope,name,arguments,call_id,timeout):
        async def execute():
            # mcp==2.3.0 API (same pin as mcp_server): streamable_http_client + a
            # pre-configured httpx client carrying the per-call headers.
            from mcp import ClientSession
            from mcp.client.streamable_http import create_mcp_http_client, streamable_http_client
            headers={'Authorization':'Bearer '+scope.credential,'X-Service-Key':self.key,'X-Call-ID':call_id}
            async with create_mcp_http_client(headers=headers) as http:
                async with streamable_http_client(self.url,http_client=http,terminate_on_close=False) as (read,write):
                    async with ClientSession(read,write) as session:
                        await session.initialize()
                        result=await session.call_tool(name,arguments)
                        if getattr(result,'is_error',True): raise RuntimeError('MCP error')
                        content=getattr(result,'structured_content',None)
                        if content is None: raise ValueError('structured receipt required')
                        return content
        async def bounded(): return await asyncio.wait_for(execute(),timeout=timeout)
        return asyncio.run(bounded())

FALLBACK = 'I could not complete that just now. The seller can review this conversation.'

class Poller:
    """Pull work from the backend's run queue (/internal/agent-runs/claim).

    The backend never calls the harness inside a buyer request (that would hold
    the market lock for a whole agent turn). Begin-negotiation runs carry no
    buyer text, so they are completed without a model call. Buyer-confirmation
    and finance-approval events close the backend-selected confirmed offer via
    MCP without asking the model to reinterpret the buyer's consent."""
    def __init__(self, agent, backend_url, key, post=None):
        self.agent, self.url, self.key = agent, backend_url.rstrip('/'), key
        self.post = post or self._post
    def _post(self, path):
        req = Request(self.url + path, b'', {'X-Harness-Key': self.key, 'Content-Type': 'application/json'})
        with urlopen(req, timeout=10) as r:
            raw = r.read(131073)
            return r.status, (json.loads(raw) if raw else None)
    def once(self):
        status, env = self.post('/internal/agent-runs/claim')
        if status == 204 or not env: return None
        ctx = env['context']
        scope = Scope(buyer_id=str(ctx['buyer_id']), listing_id=str(ctx['listing_id']), seller_id=str(ctx['seller_id']),
                      negotiation_id=str(ctx['negotiation_id']), run_id=env['run_id'],
                      message_id=str(ctx.get('message_id') or 0), credential=env['credential'])
        result = {'status': 'no_buyer_message'}
        try:
            if ctx.get('trigger') in ('buyer_confirmation', 'finance_approval'):
                state = self.agent.backend.authorize(scope)
                offer_id = ctx.get('confirmed_offer_id')
                if (not offer_id or state.get('enabled') is not True or state.get('step') != 'closing'
                        or 'accept_deal' not in state.get('allowed_tools', [])):
                    result = {'status': 'closing_not_permitted'}
                else:
                    call_id = 'close-' + scope.run_id
                    event = {'call_id': call_id, 'tool': 'accept_deal'}
                    self.agent.backend.audit(scope, {**event, 'status': 'requested'})
                    started = time.monotonic()
                    try:
                        result = self.agent.dispatcher.call(scope, 'accept_deal', {'offer_id': str(offer_id)}, call_id, 30)
                    except Exception as error:
                        report_audit(self.agent.backend, scope, {**event, 'status': 'execution_unknown',
                                     'reason': 'dispatch_timeout' if isinstance(error, TimeoutError) else 'dispatch_failure',
                                     'elapsed_ms': round((time.monotonic()-started)*1000)})
                        result = {'status': 'execution_unknown'}
            elif ctx.get('buyer_message'):
                result = self.agent.run(scope, ctx['buyer_message'])
                if result.get('status') != 'completed':
                    self.agent.backend.validate_reply(scope, FALLBACK)
        except Exception:
            result = {'status': 'error'}
        finally:
            self.post(f"/internal/agent-runs/{env['run_id']}/complete")
        logging.getLogger(__name__).info('Agent run result=%s', result.get('status'))
        return result
    def forever(self, interval=1.0):
        while True:
            try:
                if self.once() is None: time.sleep(interval)
            except Exception:
                time.sleep(interval * 5)

def main():
    logging.basicConfig(level=logging.INFO, format='%(levelname)s %(message)s')
    key=os.environ['HARNESS_SERVICE_KEY']
    agent=Harness(BackendHTTP(os.environ['BACKEND_URL'],key),MCPDispatcher(os.environ['MCP_URL'],os.environ['MCP_SERVICE_KEY']),model_from_env())
    if os.environ.get('HARNESS_MODE', 'poll') == 'poll':
        import threading
        threading.Thread(target=Poller(agent, os.environ['BACKEND_URL'], key).forever, daemon=True).start()
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args): pass
        def do_POST(self):
            status=200
            try:
                if self.path!='/run': status,result=404,{'status':'not_found'}
                elif not hmac.compare_digest(self.headers.get('X-Service-Key',''),key): status,result=403,{'status':'forbidden'}
                else:
                    size=int(self.headers.get('Content-Length','0'))
                    if not 0<size<=16384: raise ValueError('size')
                    data=json.loads(self.rfile.read(size)); scope=Scope(**data['scope'])
                    if any(type(v) is not str or not v or len(v)>4096 for v in asdict(scope).values()): raise ValueError('scope')
                    result=agent.run(scope,data['buyer_message'])
            except Exception: status,result=400,{'status':'invalid_request'}
            body=json.dumps(result).encode(); self.send_response(status); self.send_header('Content-Type','application/json'); self.send_header('Content-Length',str(len(body))); self.end_headers(); self.wfile.write(body)
    ThreadingHTTPServer((os.environ.get('HARNESS_HOST','0.0.0.0'),int(os.environ.get('HARNESS_PORT','8080'))),Handler).serve_forever()
if __name__=='__main__': main()
