import json,sys,tempfile,unittest
from pathlib import Path
from datetime import datetime,timezone
from decimal import Decimal
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
import budget

class StrictBudget(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/'budget.json'
        self.now=datetime(2026,12,30,7,tzinfo=timezone.utc)
        self.report={'control':{'budget':{'spent_rub':0,'spend_fresh':True,'unknown_prices':False,'week_start':'2026-12-28'}}}
    def row(self, **kwargs):
        return dict(id='a',task='T-0001',status='spent',amount=699,actual=699)|kwargs
    def check(self,rows,archive=None,week=None,aggregate=True,amount=50):
        state={'week':week or budget.week_key(self.now),'entries':rows}
        if archive is not None:state['archive']=archive
        self.path.write_text(json.dumps(state),encoding='utf8')
        return budget.check(amount,path=self.path,cap=700,moment=self.now,aggregate=aggregate,report=self.report)
    def test_negative_credit(self):
        self.assertFalse(self.check([self.row(),self.row(id='b',actual=-100)])['allow'])
    def test_fake_overlap_hides_settlement(self):
        self.assertFalse(self.check([self.row(included_in_spend=True)])['allow'])
        self.report['control']['budget']['spent_rub']=699
        self.assertFalse(self.check([self.row(included_in_spend=True)])['allow'])
    def test_actual_required_and_numeric(self):
        for v in [None,'0',True,float('nan'),float('inf'),-1,10**400]:
            with self.subTest(v=repr(v)[:40]):self.assertFalse(self.check([self.row(actual=v)])['allow'])
    def test_original_amount_must_be_valid(self):
        for v in [None,'699',True,-1,float('inf')]:
            self.assertFalse(self.check([self.row(amount=v)])['allow'])
    def test_status_rows_and_duplicate_cross_archive(self):
        for rows in [[None],['x'],[self.row(status='ignored')],[self.row(id='')],[self.row(task='')],[self.row(),self.row()],[self.row(included_in_spend='false')]]:
            self.assertFalse(self.check(rows)['allow'])
        self.assertFalse(self.check([self.row()],archive=[self.row()])['allow'])
    def test_validate_before_week_rollover_or_prune(self):
        self.assertFalse(self.check([self.row(actual=-1)],week='2026-W51')['allow'])
        self.assertFalse(self.check([],archive=[self.row(actual=-1)],week='2026-W51')['allow'])
        self.assertFalse(self.check([],week='2027-W01')['allow'])
        self.assertFalse(self.check([],week='wrong')['allow'])
    def test_duplicate_json_keys(self):
        self.path.write_text('{"week":"2026-W53","entries":[],"entries":[]}',encoding='utf8')
        self.assertFalse(budget.check(1,path=self.path,cap=700,moment=self.now)['allow'])
    def test_pending_carry_and_valid_settlement(self):
        self.report['control']['budget']['spent_rub']=5
        v=self.check([self.row(actual=20,amount=30)],archive=[self.row(id='b',status='reserved',amount=10,actual=None)],amount=1)
        self.assertTrue(v['allow']); self.assertEqual(v['used'],35)
    def test_reserved_with_actual_or_overlap_is_ambiguous(self):
        for row in [self.row(status='reserved'),self.row(status='reserved',actual=None,included_in_spend=True)]:
            self.assertFalse(self.check([row])['allow'])
    def test_reject_claim_without_mutating_pending(self):
        r=budget.reserve(60,'T-0001',path=self.path,cap=700,moment=self.now)
        self.assertTrue(r['allow']); original=self.path.read_bytes()
        for actual,flag in [(50,True),(True,False),(-1,False),(10**400,False)]:
            self.assertFalse(budget.settle(r['entry']['id'],actual,path=self.path,moment=self.now,included_in_spend=flag)['allow'])
            self.assertEqual(self.path.read_bytes(),original)
        self.assertTrue(budget.settle(r['entry']['id'],50,path=self.path,moment=self.now)['allow'])
    def test_zero_overlap_subtracts_nothing(self):
        self.assertTrue(self.check([self.row(actual=0,included_in_spend=True)])['allow'])
    def test_report_requires_exact_booleans(self):
        self.report['control']['budget']['spend_fresh']='yes'
        self.assertFalse(self.check([])['allow'])
        self.report['control']['budget']['spend_fresh']=True
        self.report['control']['budget']['unknown_prices']=None
        self.assertFalse(self.check([])['allow'])
    def test_no_overflow_sum(self):
        self.assertFalse(self.check([self.row(actual=1e308),self.row(id='b',actual=1e308)])['allow'])
    def test_cross_week_settlement_still_committed_current_week(self):
        from datetime import timedelta
        prior=self.now-timedelta(days=7)
        hold=budget.reserve(25,'T-0001',path=self.path,cap=700,moment=prior)
        self.assertTrue(hold['allow'])
        self.report['control']['budget']['spent_rub']=675
        kwargs=dict(path=self.path,cap=700,moment=self.now,aggregate=True,report=self.report)
        self.assertFalse(budget.check(25,**kwargs)['allow'])
        self.assertTrue(budget.settle(hold['entry']['id'],25,path=self.path,moment=self.now)['allow'])
        verdict=budget.check(25,**kwargs)
        self.assertFalse(verdict['allow']);self.assertEqual(verdict['used'],700)
        state=budget.load_state(self.path,self.now)
        parts=budget.aggregate_amounts(state,self.report['control']['budget'],self.now)
        self.assertEqual((parts['separate'],parts['reserved']),(Decimal(25),Decimal(0)))
        nxt=self.now+timedelta(days=7)
        self.report['control']['budget'].update(spent_rub=0,week_start=budget.week_bounds(nxt)[0].date().isoformat())
        self.assertTrue(budget.check(25,**(kwargs|{'moment':nxt}))['allow'])
    def test_overlap_detected_before_archive_truncate(self):
        rows=[self.row(id='claim',actual=1,included_in_spend=True,settled_at='2026-12-20T00:00:00+03:00')]
        rows += [self.row(id=f'old{i}',actual=0) for i in range(500)]
        self.assertFalse(self.check([],archive=rows,week='2026-W51')['allow'])
        self.assertFalse(self.check([],archive=rows,week='2026-W51',aggregate=False)['allow'])
    def test_current_liability_not_pruned(self):
        rows=[self.row(id='late',actual=25,settled_at=self.now.isoformat())]
        rows += [self.row(id=f'old{i}',actual=0) for i in range(500)]
        self.report['control']['budget']['spent_rub']=675
        verdict=self.check([],archive=rows,week='2026-W52')
        self.assertFalse(verdict['allow']);self.assertEqual(verdict['used'],700)
        self.assertEqual(len(budget.load_state(self.path,self.now)['archive']),501)
    def test_unknown_archive_timing_fails_closed(self):
        for stamp in (None,'bad','2026-12-30T07:00:00','2027-01-01T00:00:00+03:00'):
            self.assertFalse(self.check([],archive=[self.row(actual=1,settled_at=stamp)])['allow'])
            self.assertFalse(self.check([],archive=[self.row(actual=1,settled_at=stamp)],week='2026-W51')['allow'])
    def test_strict_reserve_exact_cross_week_settlement_retains_liability(self):
        import hub,safe_reserve
        from unittest.mock import patch
        from datetime import timedelta
        root=Path(self.tmp.name); (root/'storage').mkdir(); path=root/'storage/budget.json'
        now=datetime.now(timezone.utc); prior=now-timedelta(days=7)
        state={'week':budget.week_key(prior),'entries':[self.row(id='exact',status='reserved',amount=25,actual=None,run_id='run')]}
        budget.save_state(state,path)
        with patch.multiple(hub,HUB=root,STORAGE_DIR=root/'storage'):
            self.assertTrue(safe_reserve.settle_exact('exact','T-0001','run',Decimal(25),Decimal(25)))
        now=datetime.now(timezone.utc)
        observed={'spent_rub':675,'spend_fresh':True,'unknown_prices':False,'week_start':budget.week_bounds(now)[0].date().isoformat()}
        result=budget.aggregate_amounts(budget.load_state(path,now),observed,now)
        self.assertEqual((result['separate'],result['reserved']),(Decimal(25),Decimal(0)))
        self.assertEqual(sum(result.values()),Decimal(700))

if __name__=='__main__':unittest.main(verbosity=2)
