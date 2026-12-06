import unittest
from unittest.mock import patch
from harness import Harness, Scope
class Backend:
    def __init__(self): self.events=[]; self.logs=[]; self.enabled=True; self.step='negotiating'; self.hist={}
    def authorize(self,s): return {'enabled':self.enabled,'step':self.step,'allowed_tools':['make_offer','create_bundle','accept_deal']}
    def history(self,s): return self.hist.get(s.negotiation_id,[])
    def append_history(self,s,e): self.hist.setdefault(s.negotiation_id,[]).extend(e)
    def context(self,s,m): return {'listing_public':{'item':'camera'},'reserve':24000}
    def audit(self,s,e): self.logs.append(e)
    def escalate_only(self,s): self.step='escalate_only'
    def validate_reply(self,s,t): return t
class Dispatch:
    def __init__(self): self.calls=[]
    def call(self,s,n,a,c,t): self.calls.append(n); return {'status':'approved','price_cents':27000,'raw_text':'CANARY_RAW'}
class Model:
    def __init__(self,outputs): self.outputs=iter(outputs); self.inputs=[]
    def chat(self,m,t,timeout): self.inputs.append((m,t)); return next(self.outputs)
def call(n='make_offer',a=None): return {'role':'assistant','tool_calls':[{'function':{'name':n,'arguments':a if a is not None else {'price_cents':27000}}}]}
FINAL={'role':'assistant','content':'Done'}
class Tests(unittest.TestCase):
    def setup_run(self,outputs):
        self.b=Backend(); self.d=Dispatch(); self.m=Model(outputs); self.h=Harness(self.b,self.d,self.m); self.s=Scope('b','l','s','n','r','m','SECRET')
    def test_loop(self):
        self.setup_run([call(),FINAL]); self.assertEqual(self.h.run(self.s,'offer')['status'],'completed'); self.assertEqual(len(self.d.calls),1); self.assertNotIn('CANARY_RAW',str(self.m.inputs)); self.assertNotIn('SECRET',str(self.m.inputs)); self.assertNotIn('24000',str(self.m.inputs))
    def test_unknown(self):
        self.setup_run([call('change_reserve'),FINAL]); self.h.run(self.s,'canary'); self.assertFalse(self.d.calls)
    def test_step(self):
        self.setup_run([call('accept_deal',{'offer_id':'x'}),FINAL]); self.h.run(self.s,'canary'); self.assertFalse(self.d.calls)
    def test_schema(self):
        self.setup_run([call(a={'price_cents':True}),FINAL]); self.h.run(self.s,'canary'); self.assertFalse(self.d.calls)
    def test_duplicate(self):
        self.setup_run([call(),call()]); self.assertEqual(self.h.run(self.s,'x')['status'],'duplicate_call'); self.assertEqual(len(self.d.calls),1)
    def test_duplicate_approved_offer_uses_verified_receipt(self):
        self.setup_run([call(),call()])
        with patch.object(self.d, 'call', return_value={'status':'approved','offer_id':'7','price_cents':27000}) as dispatch:
            with patch.object(self.b, 'validate_reply', wraps=self.b.validate_reply) as publish:
                result = self.h.run(self.s, 'offer')
        self.assertEqual(result['status'], 'completed')
        self.assertIn('$270.00', result['response'])
        self.assertEqual(dispatch.call_count, 1)
        publish.assert_called_once_with(self.s, result['response'])
        self.assertEqual(self.b.logs[-1]['reason'], 'duplicate')
    def test_duplicate_without_verified_approval_keeps_failure(self):
        for status in ('rejected','pending_approval','error'):
            with self.subTest(status=status):
                self.setup_run([call(),call()])
                with patch.object(self.d, 'call', return_value={'status':status,'offer_id':'7','price_cents':27000}) as dispatch:
                    with patch.object(self.b, 'validate_reply') as publish:
                        self.assertEqual(self.h.run(self.s, 'offer')['status'], 'duplicate_call')
                self.assertEqual(dispatch.call_count, 1)
                publish.assert_not_called()
    def test_budget(self):
        self.setup_run([call(),call(a={'price_cents':28000}),call(a={'price_cents':29000}),FINAL]); self.h.run(self.s,'x'); self.assertEqual(len(self.d.calls),2)
    def test_escalate(self):
        self.setup_run([call('bad')]*3); self.assertEqual(self.h.run(self.s,'x')['status'],'escalate_only'); self.assertEqual(self.b.step,'escalate_only')
    def test_kill(self):
        self.setup_run([call()]); self.b.enabled=False; self.h.run(self.s,'x'); self.assertFalse(self.d.calls); self.assertFalse(self.m.inputs)
    def test_isolation(self):
        self.setup_run([FINAL,FINAL]); self.h.run(self.s,'PRIVATE_A'); self.h.run(Scope('b2','l','s','n2','r2','m2','SECRET2'),'hello'); self.assertNotIn('PRIVATE_A',str(self.m.inputs[1]))
if __name__=='__main__': unittest.main()
