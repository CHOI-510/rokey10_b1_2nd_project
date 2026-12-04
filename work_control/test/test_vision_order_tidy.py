import unittest
from types import SimpleNamespace as NS
from contextlib import nullcontext
from work_common.types import JobKind, Outcome
from work_control.tasks.tidy import _run_vision_order_tidy, run_tidy
from work_control.tasks.base import TaskEnd

def target(name, confidence=.9, heading=True):
    return NS(class_id=name, confidence=confidence, heading_known=heading,
              point_mm=[400., 0., 40.], yaw_deg=45.)

class VisionOrderTests(unittest.TestCase):
    def context(self, targets, *, rough=None, attempts=None, pending=(), mode='guard', enabled=True):
        c=NS(cfg=NS(tools={'hammer':{},'wrench':{}}, control={'tidy':{'max_rounds':2,'vision_order':enabled}},
                    load=lambda _: {'table_overlap':{'mode':mode}}),
             job=NS(payload={'vision_order_attempts':attempts or {}},job_id='J1'), min_conf=.5,
             require_ready=lambda *a:None, check_stop=lambda:None, event=lambda *a:None,
             announce=lambda *a:None, commit=nullcontext, world=NS(set_tool=lambda *a:None))
        c.calls=[]; c.jobs=[]
        c.sched=NS(pending_items=lambda k:list(pending) if k==JobKind.FETCH else [], submit=c.jobs.append)
        def locate(process, classes=(), point=None, preserve_order=False):
            c.calls.append((process,tuple(classes),point,preserve_order))
            return (rough if rough is not None else [target('hammer'),target('wrench')]) if process=='table_scan' else targets
        c.locate=locate
        return c
    def test_rank_order_not_confidence(self):
        c=self.context([target('wrench',.6),target('hammer',.99)])
        self.assertEqual(run_tidy(c)[0],Outcome.PASS)
        self.assertEqual(c.jobs[0].item,'wrench')
        self.assertEqual(c.jobs[0].kind,JobKind.STOW)
        self.assertEqual(c.calls[-1][1],());self.assertTrue(c.calls[-1][3])
        self.assertEqual(c.jobs[0].payload,{'vision_order_selected':True})
        self.assertEqual(c.jobs[1].kind,JobKind.TIDY)
        self.assertEqual(c.jobs[1].payload,{'vision_order_attempts':{'wrench':1}})
    def test_reserved_fetch_not_selected(self):
        c=self.context([target('wrench'),target('hammer')],pending=('wrench',))
        _run_vision_order_tidy(c);self.assertEqual(c.jobs[0].item,'hammer')
    def test_unknown_heading_skipped(self):
        c=self.context([target('wrench',heading=False),target('hammer')])
        _run_vision_order_tidy(c);self.assertEqual(c.jobs[0].item,'hammer')
    def test_no_valid_target(self):
        c=self.context([]);self.assertEqual(_run_vision_order_tidy(c)[0],Outcome.HOLD);self.assertEqual(c.jobs,[])
    def test_attempt_limit(self):
        c=self.context([target('wrench'),target('hammer')],attempts={'wrench':2})
        _run_vision_order_tidy(c);self.assertEqual(c.jobs[0].item,'hammer')
    def test_guard_required(self):
        c=self.context([],mode='off')
        with self.assertRaises(TaskEnd): _run_vision_order_tidy(c)
    def test_empty_table(self):
        c=self.context([],rough=[]);self.assertEqual(_run_vision_order_tidy(c),(Outcome.PASS,'tidy_done'));self.assertEqual(c.jobs,[])
    def test_duplicate_class(self):
        c=self.context([],rough=[target('hammer'),target('hammer')])
        with self.assertRaises(TaskEnd): _run_vision_order_tidy(c)
    def test_unrecognized_class_never_queued(self):
        c=self.context([target('other')]);self.assertEqual(_run_vision_order_tidy(c)[0],Outcome.HOLD);self.assertEqual(c.jobs,[])
    def test_service_failure_not_swallowed(self):
        c=self.context([]);old=c.locate
        def fail(process,*a,**kw):
            if process=='table_refine': raise TaskEnd(Outcome.HOLD,'vision_failed')
            return old(process,*a,**kw)
        c.locate=fail
        with self.assertRaises(TaskEnd): _run_vision_order_tidy(c)
        self.assertEqual(c.jobs,[])
