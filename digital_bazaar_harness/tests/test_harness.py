import unittest
import json
from unittest.mock import patch
from harness import Harness, Scope, Ollama, offer_reply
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
    def test_offer_language_varies_without_inventing_prices_or_confirmation_claims(self):
        texts={offer_reply(Scope('b','l','s','n',f'run{i}','m','secret'),{'price_cents':28500},'counter') for i in range(12)}
        self.assertGreater(len(texts),1)
        self.assertTrue(all('$285.00' in text and 'confirm it in the workspace' not in text for text in texts))
        self.assertNotIn('free shipping',offer_reply(Scope('b','l','s','n','r','m','s'),{'price_cents':28500},'shipping'))

    def test_bundle_suggestion_is_optional_and_does_not_include_the_item(self):
        scope=Scope('b','l','s','n','r','m','s')
        decisions={'bundle_options':[{'add_on_label':'lens'}]}
        text=offer_reply(scope,{'price_cents':28500},'counter','bundle',decisions)
        self.assertIn('we can look at a bundle',text)
        self.assertIn('a lens',text)
        self.assertNotIn('lens is included',text)
        repeated=offer_reply(scope,{'price_cents':28500},'counter','bundle',decisions,[{'kind':'assistant','text':text}])
        self.assertNotIn('bundle',repeated)

    def test_shipping_strategy_only_uses_the_backend_offer_and_requires_permission(self):
        for permitted in (True,False):
            with self.subTest(permitted=permitted):
                self.setup_run([])
                reference={'policy_decisions':{'open_offer_cents':30000,'offer_choices_cents':[],
                    'free_shipping_allowed':permitted,'bargaining_request':True,
                    'open_offer':{'offer_id':'7','price_cents':30000,'shipping':'standard','listing_ids':['1']}}}
                state={'enabled':True,'step':'approved_offer_open','allowed_tools':['make_offer','set_shipping_terms']}
                with patch.object(self.b,'authorize',return_value=state),patch.object(self.b,'context',return_value=reference), \
                     patch.object(self.m,'plan_strategy',create=True,return_value={'action':'shipping'}), \
                     patch.object(self.d,'call',return_value={'status':'approved','offer_id':'7','price_cents':30000,'shipping':'free'}) as dispatch:
                    result=self.h.run(self.s,'Can we do something about the price?')
                self.assertEqual(result['status'],'completed')
                self.assertEqual(dispatch.call_count,1 if permitted else 0)
                self.assertEqual('free shipping' in result['response'],permitted)
                if permitted:
                    self.assertEqual(dispatch.call_args.args[1:3],('set_shipping_terms',{'offer_id':'7','shipping_option':'free'}))
    def setup_run(self,outputs):
        self.b=Backend(); self.d=Dispatch(); self.m=Model(outputs); self.h=Harness(self.b,self.d,self.m); self.s=Scope('b','l','s','n','r','m','SECRET')
    def test_loop(self):
        self.setup_run([call(),FINAL]); self.assertEqual(self.h.run(self.s,'offer')['status'],'completed'); self.assertEqual(len(self.d.calls),1); self.assertNotIn('CANARY_RAW',str(self.m.inputs)); self.assertNotIn('SECRET',str(self.m.inputs)); self.assertNotIn('24000',str(self.m.inputs))
    def test_dispatch_timeout_is_correlated_and_stops_without_retry(self):
        self.setup_run([call(), FINAL])
        with patch.object(self.d, 'call', side_effect=TimeoutError) as dispatch:
            result = self.h.run(self.s, 'offer')
        self.assertEqual(result['status'], 'execution_unknown')
        self.assertEqual(dispatch.call_count, 1)
        requested, terminal = self.b.logs
        self.assertEqual(requested['call_id'], terminal['call_id'])
        self.assertEqual(terminal['reason'], 'dispatch_timeout')
        self.assertGreaterEqual(terminal['elapsed_ms'], 0)

    def test_model_timeout_is_reported_without_dispatch(self):
        self.setup_run([])
        with patch.object(self.m, 'chat', side_effect=TimeoutError):
            result = self.h.run(self.s, 'offer')
        self.assertEqual(result['status'], 'error')
        self.assertFalse(self.d.calls)
        self.assertEqual(self.b.logs[-1]['reason'], 'run_timeout')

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
        self.assertEqual(len(self.m.inputs),1)  # verified approval ends the turn before another model write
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
    def test_structured_strategy_chooses_hold_accept_or_higher_counter(self):
        for action, price, eligible, choices, expected in (
            ('hold', None, 29000, [29000], None),
            ('accept', None, 29000, [29000], 29000),
            ('counter', 28500, 27500, [28500, 27500], 28500),
            ('counter', 24000, 27500, [28500, 27500], None),
        ):
            with self.subTest(action=action, price=price):
                self.setup_run([])
                decision={'action':action}
                if price is not None: decision['price_cents']=price
                ref={'policy_decisions':{'open_offer_cents':30000,'offer_choices_cents':choices,
                                         'accept_buyer_price_cents':eligible}}
                with patch.object(self.b,'context',return_value=ref), \
                     patch.object(self.m,'plan_strategy',create=True,return_value=decision), \
                     patch.object(self.d,'call',return_value={'status':'approved','offer_id':'7','price_cents':expected or 30000}) as dispatch:
                    result=self.h.run(self.s,'Can you do better?')
                self.assertEqual(result['status'],'completed')
                self.assertIn(f'${(expected or 30000)//100}.{(expected or 30000)%100:02d}',result['response'])
                self.assertEqual(dispatch.call_count,0 if expected is None else 1)
                if expected is not None: self.assertEqual(dispatch.call_args.args[2],{'price_cents':expected})
                self.assertFalse(self.m.inputs)  # strategy changes are not a second unbounded chat call
    def test_invalid_strategy_holds_without_a_write(self):
        self.setup_run([])
        ref={'policy_decisions':{'open_offer_cents':30000,'offer_choices_cents':[29000],
                                 'accept_buyer_price_cents':29000}}
        with patch.object(self.b,'context',return_value=ref), \
             patch.object(self.m,'plan_strategy',create=True,side_effect=TimeoutError()):
            result=self.h.run(self.s,'Can you do better?')
        self.assertEqual(result['status'],'completed')
        self.assertIn('$300.00',result['response'])
        self.assertFalse(self.d.calls)
        self.assertEqual(self.b.logs[-1]['reason'],'strategy_timeout')
    def test_continue_strategy_answers_without_offer_tool(self):
        self.setup_run([FINAL])
        ref={'policy_decisions':{'open_offer_cents':30000,'offer_choices_cents':[29000]}}
        with patch.object(self.b,'context',return_value=ref), \
             patch.object(self.m,'plan_strategy',create=True,return_value={'action':'continue'}):
            self.assertEqual(self.h.run(self.s,'Does the shutter work?')['status'],'completed')
        self.assertFalse(self.d.calls)
        self.assertNotIn('make_offer',[t['function']['name'] for t in self.m.inputs[0][1]])
    def test_strategy_model_has_no_tools_and_requires_complete_json(self):
        from unittest.mock import MagicMock
        response=MagicMock()
        response.__enter__.return_value.read.return_value=json.dumps({'done':True,'message':{'content':'{"action":"keep_current_offer"}'}}).encode()
        data={'reference':{'policy_decisions':{'open_offer_cents':30000,'eligible_buyer_price_cents':27500,
                                              'offer_choices_cents':[28500,27500]}},'buyer':'test'}
        with patch('harness.urlopen',return_value=response) as request:
            self.assertEqual(Ollama().plan_strategy(data,5),{'action':'hold'})
            body=json.loads(request.call_args.args[0].data)
            self.assertNotIn('tools',body)
            self.assertEqual(body['format']['properties']['action']['enum'],['keep_current_offer','accept_buyer_bid','make_counter_offer','handle_non_price_request'])
            self.assertEqual(body['format']['properties']['price_cents']['enum'],[28500])
        response.__enter__.return_value.read.return_value=json.dumps({'done':False,'message':{'content':'{"action":"keep_current_offer"}'}}).encode()
        with patch('harness.urlopen',return_value=response), self.assertRaises(ValueError):
            Ollama().plan_strategy(data,5)
if __name__=='__main__': unittest.main()
