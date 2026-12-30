"""Explicit actual self-report by Dot: one independent handle per task, no inference or timer."""
import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from role_execution import attest_dot as attest


def take_task(root, task, reference, *, observed_running, plan=None, note=None, run=subprocess.run, publish=attest):
    """Only a Dot actor actually starting its own work may call this operation.

    A task transition and a signal are separate operations. Never roll back a
    successful transition because the latter failed, and never report a signal
    when the task CLI rejected the operation. No automatic retry or heartbeat.
    """
    if not observed_running or not re.fullmatch(r'T-[0-9]{4,8}', task or ''):
        raise ValueError('explicit actual Dot task start required')
    if not re.fullmatch(re.escape(task)+r':[0-9a-f]{64}', reference or ''):
        raise ValueError('exact current task reference required')
    if plan is not None and not re.fullmatch(r'P-[0-9]{4,8}', plan):
        raise ValueError('invalid plan')
    # The task CLI honors inherited AI_HUB_ROOT. Never transition one hub
    # and attest in another. Compare lexically (no dereference of an external
    # path), then explicitly bind the child to the wrapper's own absolute root.
    root=Path(os.path.abspath(root))
    env=os.environ.copy()
    override=env.get('AI_HUB_ROOT')
    if override and os.path.normcase(os.path.abspath(override))!=os.path.normcase(str(root)):
        return 1,{'task':'not-started-root-mismatch','signal':'not-attempted'}
    env['AI_HUB_ROOT']=str(root)
    argv=[sys.executable,'-B',str(root/'tools/hub.py'),'task','start',task,'--ref',reference]
    if note is not None:argv.extend(['--note',note])
    try:
        result=run(argv,check=False,env=env)
    except OSError:
        return 1,{'task':'unknown','signal':'not-attempted'}
    if result.returncode!=0:
        return 1,{'task':'not-confirmed','signal':'not-attempted'}
    try:
        handle=publish(Path(root),'start',task=task,plan=plan)
    except (ValueError,OSError,TypeError,KeyError):
        return 2,{'task':'started','signal':'not-confirmed'}
    return 0,{'task':'started','signal':'published','attempt':handle}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('phase',choices=['start','heartbeat','reobserve','done','error','take-task'])
    for name in ('attempt','task','plan','ref','note'):parser.add_argument('--'+name)
    parser.add_argument('--observed-running',action='store_true',help='I am Dot actually starting my own task now, not merely changing its card')
    args=parser.parse_args(); root=Path(__file__).resolve().parents[1]
    try:
        if args.phase=='take-task':
            if args.attempt is not None:raise ValueError('take-task cannot reuse a handle')
            code,result=take_task(root,args.task,args.ref,observed_running=args.observed_running,plan=args.plan,note=args.note)
            print(json.dumps(result));return code
        if args.ref is not None or args.note is not None or args.observed_running:
            parser.error('--ref, --note and --observed-running are take-task options only. For actual work already in RUNNING, use start --task T-XXXX [--plan P-XXXX] with no such options. For standalone actual work use start without options. No observation published.')
        print(attest(root,args.phase,attempt=args.attempt,task=args.task,plan=args.plan));return 0
    except (ValueError,OSError,TypeError,KeyError):parser.error('Dot attestation rejected; no observation published')


if __name__=='__main__':
    sys.exit(main())
