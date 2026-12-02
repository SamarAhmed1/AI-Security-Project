"""Internal HTTP service. Requires backend-issued run credentials and service auth."""
import os, json, hmac, asyncio
from dataclasses import asdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.request import Request, urlopen
from harness import Harness, Scope, Ollama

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
            from mcp import ClientSession
            from mcp.client.streamable_http import streamablehttp_client
            headers={'Authorization':'Bearer '+scope.credential,'X-Service-Key':self.key,'X-Call-ID':call_id}
            async with streamablehttp_client(self.url,headers=headers) as (read,write,_):
                async with ClientSession(read,write) as session:
                    await session.initialize()
                    result=await session.call_tool(name,arguments)
                    if result.isError: raise RuntimeError('MCP error')
                    if result.structuredContent is None: raise ValueError('structured receipt required')
                    return result.structuredContent
        async def bounded(): return await asyncio.wait_for(execute(),timeout=timeout)
        return asyncio.run(bounded())

def main():
    key=os.environ['HARNESS_SERVICE_KEY']
    agent=Harness(BackendHTTP(os.environ['BACKEND_URL'],key),MCPDispatcher(os.environ['MCP_URL'],os.environ['MCP_SERVICE_KEY']),Ollama(os.environ['OLLAMA_MODEL'],os.environ.get('OLLAMA_HOST','http://ollama:11434')))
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
    ThreadingHTTPServer(('0.0.0.0',8080),Handler).serve_forever()
if __name__=='__main__': main()
