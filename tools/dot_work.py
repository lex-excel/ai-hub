"""Explicit actual self-report by Dot: one independent handle per task, no inference or timer."""
import argparse
from pathlib import Path
from role_execution import attest_dot as attest

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('phase',choices=['start','heartbeat','reobserve','done','error'])
    for name in ('attempt','task','plan'):parser.add_argument('--'+name)
    try:print(attest(Path(__file__).resolve().parents[1],**vars(parser.parse_args())))
    except (ValueError,OSError,TypeError,KeyError):parser.error('Dot attestation rejected; no observation published')
