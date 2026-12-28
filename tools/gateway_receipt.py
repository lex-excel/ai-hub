"""TEST-only pure receipt boundary for the existing localhost Flash gateway.
No auth, file operations, network or paid execution. Never treat HTTP 200 alone as settlement.
"""
from decimal import Decimal, ROUND_CEILING
import hashlib
import re

ALIAS='deepseek/chat'
FLASH={'deepseek-flash','deepseek/deepseek-flash','deepseek-v4.1-flash-1214'}


def clean_id(value):
    return value if isinstance(value,str) and re.fullmatch(r'[A-Za-z0-9_.:-]{8,200}',value) else None


def capture(http_status, headers):
    lower={str(k).lower():v for k,v in headers.items()}
    call_id=clean_id(lower.get('x-litellm-call-id'))
    return {'http_status':int(http_status),'call_id':call_id,'state':'hold_pending_receipt'}


def settle_evidence(captured, log, *, max_input, max_output, reserve_rub, input_usd="0.30", output_usd="1.20", fx="90"):
    """Require one exact call-ID match; no cost guess on unknown result."""
    if captured.get('http_status')!=200 or not clean_id(captured.get('call_id')):
        return None
    if captured['call_id'] not in (log.get('request_id'),log.get('litellm_call_id')):
        return None
    if log.get('model_group')!=ALIAS or str(log.get('model','')).lower() not in FLASH or log.get('custom_llm_provider')!='deepseek':
        return None
    if log.get('status')!='success':
        return None
    i,o=log.get('prompt_tokens'),log.get('completion_tokens')
    if type(i) is not int or type(o) is not int or not 0<=i<=max_input or not 0<=o<=max_output:
        return None
    if log.get('total_tokens')!=i+o:
        return None
    try:
        spend=Decimal(str(log['spend']))
        held=Decimal(str(reserve_rub))
        rate_in,rate_out,rate_fx=Decimal(str(input_usd)),Decimal(str(output_usd)),Decimal(str(fx))
        if not all(x.is_finite() and x>0 for x in (rate_in,rate_out,rate_fx)):
            return None
        peak=((rate_in*i+rate_out*o)*rate_fx/Decimal(1000000)).quantize(Decimal('0.01'),rounding=ROUND_CEILING)
        reported=(spend*rate_fx).quantize(Decimal('0.01'),rounding=ROUND_CEILING)
    except (ArithmeticError,KeyError,ValueError):
        return None
    if not spend.is_finite() or spend<0 or not held.is_finite() or held<0 or max(peak,reported)>held:
        return None
    return {'actual_rub':str(max(peak,reported)),'prompt_tokens':i,'completion_tokens':o,'model':'deepseek-flash','receipt_sha256':hashlib.sha256(captured['call_id'].encode()).hexdigest()}
