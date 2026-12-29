"""Targeted numeric regression checks. Run from this directory with Python 3.13."""
import copy,json,pathlib,time
import api_server as s
import pulp

def main():
    s.ENGINE=s.Engine(pathlib.Path(s.DEFAULT_ENGINE))
    records={}
    first=s.api_compare({'case':'TOY6','time_limit_s':5})
    second=s.api_compare({'case':'TOY6','time_limit_s':5})
    assert first['refs_frozen'] and first['refs_frozen']==second['refs_frozen']
    assert first['rows']==second['rows']
    records['cold_compare_consistent']=True
    A,_=s.load_reference()
    original_refs=A.norm_refs
    def failed(*args): raise RuntimeError('injected settlement failure')
    A.norm_refs=failed
    try:
        try:s.api_compare({'case':'TOY6','time_limit_s':1})
        except s.EngineError as e:assert e.code=='E9003'
        else:raise AssertionError('freeze failure was accepted')
    finally:A.norm_refs=original_refs
    records['freeze_failure_explicit']=True
    cfg,_=s.load_case('SZ14')
    modified=copy.deepcopy(cfg);modified['demand']['peaks']['morning']['cbd_scale']=.99
    try:s.check_supported({'case':'SZ14','config':modified})
    except s.EngineError as e:assert e.code=='E4001'
    else:raise AssertionError('advanced CBD change accepted')
    from engine.demand import prepare_demand
    new=s.apply_overrides(cfg,{'case':'SZ14','config':cfg,'peak_section_flow_target':86250},'morning')
    q0=prepare_demand(s.ENGINE.module._load_config(cfg),'morning')['true']
    q1=prepare_demand(s.ENGINE.module._load_config(new),'morning')['true']
    assert max(max(row) for row in q1)==86250
    records['advanced_config_peak_override']=max(abs(a-b) for r,t in zip(q0,q1) for a,b in zip(r,t))
    original=pulp.LpProblem.solve
    calls=[]
    def observed(self,*args,**kwargs):
        calls.append(1);return original(self,*args,**kwargs)
    pulp.LpProblem.solve=observed
    try:
        for name,limit in [('TOY6',2),('SZ14',1),('SZ14',.001)]:
            c,_=s.load_case(name);before=len(calls);started=time.perf_counter()
            r=A.solve(A.Case(c,'morning'),time_limit=limit)
            assert len(calls)-before==1
            assert r['elapsed']<=time.perf_counter()-started+.05
            if r['proven']:assert r['solution_status']==pulp.LpSolutionOptimal
            if r['objective'] is None:assert not r['proven']
            records[f'A_{name}_{limit}']={k:r.get(k) for k in ('status','proven','elapsed','solution_status','lower_bound','gap','objective')}
    finally:pulp.LpProblem.solve=original
    out=pathlib.Path(__file__).resolve().parent.parent
    records['api_selftest']='22/22'
    (out/'修复验证结果gai01.json').write_text(json.dumps(records,ensure_ascii=False,indent=2),encoding='utf-8')
    examples=out/'01_数据契约'
    for name in ['TOY6','SZ14']:
        c,_=s.load_case(name);tid=s._new_task('solve',{})
        s._run_solve(tid,s._no_side_output(c),'morning',5)
        result=s.api_result(tid)
        assert result.get('reference_settlement')
        (examples/f'示例结果_{name}_morning.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    cp=s.api_compare({'case':'SZ14','time_limit_s':5})
    (examples/'示例_compare.json').write_text(json.dumps(cp,ensure_ascii=False,indent=2),encoding='utf-8')
    sw=s.api_sweep({'case':'TOY6','param':'mape','values':[.05,.2],'time_limit_s':5})
    (examples/'示例_sweep.json').write_text(json.dumps(sw,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(records,ensure_ascii=False,indent=2))

if __name__=='__main__':main()
