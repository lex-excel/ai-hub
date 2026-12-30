"""Bounded, project-scoped UX preferences; local evidence and explicit owner approval."""
import argparse
import hashlib
import os
import re
import tempfile
from datetime import date, datetime
from pathlib import Path
import hubio
from signal_io import bounded, checked, exclusive, pinned

LEGACY_LABELS = {
    "progress": {"stages": "Показывать этапы, проверки и ход продолжения", "final": "Краткий итог"},
    "detail": {"short": "Кратко", "full": "Подробно, с обоснованием"},
    "format": {"table": "Сравнение в таблице", "list": "Список действий"},
    "language": {"ru": "По-русски", "en": "По-английски"},
}
UX_LABELS = {
    "ux_density": {"compact": "Компактная компоновка", "spacious": "Более свободная компоновка"},
    "ux_appearance": {"existing": "Сохранять существующий визуальный стиль",
                      "dark": "Предпочтительно тёмная тема", "light": "Предпочтительно светлая тема"},
    "ux_detail": {"inline": "Детали в текущем представлении", "panel": "Детали в отдельной панели"},
    "ux_motion": {"subtle": "Сдержанная анимация", "expressive": "Выразительная анимация"},
}
LABELS = {**LEGACY_LABELS, **UX_LABELS}
FILE = "knowledge/facts/owner-format.md"
MARKER = "<!-- ux-preferences-v2 -->"
HEADER = "| date | project | key | value | action | source | scope | completion | support |"
SEPARATOR = "|---|---|---|---|---|---|---|---|---|"
MAX_BYTES = 128 * 1024
MAX_ROWS = 256
MAX_PROJECT_ROWS = 64
MAX_SOURCE_CARDS = 32
TASK = re.compile(r"T-[0-9]{4,8}")
PROJECT = re.compile(r"[a-z0-9][a-z0-9._-]{0,63}")
SHA = re.compile(r"[a-f0-9]{64}")
REF = re.compile(r"T-[0-9]{4,8}:[a-f0-9]{64}")
UX_SKILLS = frozenset({"web-design-studio", "web-ui-audit", "ux-copy-ru"})
HISTORY = re.compile(r"^- (\d{4}-\d{2}-\d{2} \d{2}:\d{2}) — "
                     r"(постановка согласована|завершена с ошибкой|завершена|статус → [A-Z_]+|взята в работу)(?= — | \()", re.M)


def sections(body, heading):
    found=re.findall(r"^## "+re.escape(heading)+r"[ \t]*\n(.*?)(?=^## |\Z)",body,re.M|re.S)
    if len(found)!=1:raise ValueError("ambiguous acceptance section")
    return found[0]


def ux_context(skills, criteria=()):
    return any(isinstance(s,dict) and s.get("name") in UX_SKILLS for s in skills) or any(
        isinstance(c,str) and c.startswith("UX preference ") for c in criteria)


class Sources:
    """Exact canonical local cards only, bounded and revalidated on every read."""
    def __init__(self,root):
        self.root=Path(root).absolute()
        self.directory=self.root/"tasks"
        self.index=None
        self.cache={}
        self.attempted=set()
        self.signatures={}

    def _inventory(self):
        before=checked(self.directory,True)
        out={}
        with os.scandir(self.directory) as it:
            for number,e in enumerate(it):
                if number>=8192:raise ValueError("card inventory limit")
                match=re.fullmatch(r"(T-[0-9]{4,8})(?:-.+)?\.md",e.name,re.I)
                if match:out.setdefault(match.group(1).upper(),[]).append(self.directory/e.name)
        after=checked(self.directory,True)
        if not os.path.samestat(before,after) or before.st_mtime_ns!=after.st_mtime_ns:
            raise OSError("card inventory changed")
        return out,before

    def card(self,task):
        if task in self.cache:return self.cache[task]
        if task in self.attempted:raise ValueError("invalid source")
        if len(self.attempted)>=MAX_SOURCE_CARDS:raise ValueError("preference source limit")
        self.attempted.add(task)
        if self.index is None:self.index,self.identity=self._inventory()
        paths=self.index.get(task,[])
        if len(paths)!=1:raise ValueError("missing or ambiguous source")
        stat=checked(paths[0])
        data=bounded(self.root,paths[0],512*1024).decode("utf-8-sig").replace("\r\n","\n").replace("\r","\n")
        after=checked(paths[0])
        if not os.path.samestat(stat,after) or (stat.st_mtime_ns,stat.st_size)!=(after.st_mtime_ns,after.st_size):
            raise OSError("source changed")
        self.signatures[paths[0]]=after
        front=hubio.FRONT_RE.match(data)
        if not front:raise ValueError("missing card metadata")
        keys=[line.split(":",1)[0].strip() for line in front.group(1).splitlines() if ":" in line]
        if len(keys)!=len(set(keys)):raise ValueError("duplicate metadata")
        meta,body=hubio.parse_frontmatter(data)
        from hub import scope_digest, _unchecked_checklist
        scope=meta.get("approved_scope")
        if (meta.get("id")!=task or meta.get("status")!="COMPLETED" or
                meta.get("level") not in ("L0","L1") or str(meta.get("scope_version"))!="2" or
                not isinstance(scope,str) or not SHA.fullmatch(scope) or scope!=scope_digest(meta,body)):
            raise ValueError("source is not a current approved completed L0/L1 task")
        criteria=sections(body,"Критерии готовности")
        result=sections(body,"Результат")
        if not result.strip():raise ValueError("missing source result")
        history=sections(body,"История")
        events=[]
        previous_time=None
        for line in history.splitlines():
            match=HISTORY.match(line)
            if not match:continue
            stamp=datetime.strptime(match.group(1),"%Y-%m-%d %H:%M")
            if previous_time is not None and stamp<previous_time:raise ValueError("invalid lifecycle chronology")
            previous_time=stamp
            events.append((match.group(2),line))
        if not events or events[-1][0]!="завершена" or not any(a=="постановка согласована" for a,_ in events[:-1]):
            raise ValueError("no current canonical approval and terminal acceptance")
        last=events[-1][1]
        if " — критерии готовности сверены" not in last or "--force" in last or _unchecked_checklist(body):
            raise ValueError("source criteria not verified")
        # Include all lifecycle events, including repeated same-minute completion.
        # A reopened/reapproved task cannot revive its previous preference evidence.
        completion=hashlib.sha256("\n".join(line for _,line in events).encode("utf-8")).hexdigest()
        self.cache[task]=(meta,criteria,scope,completion)
        return self.cache[task]

    def finish(self):
        if self.index is None:return
        index,after=self._inventory()
        if not os.path.samestat(self.identity,after) or index!=self.index:
            raise OSError("card inventory changed")
        for path,before in self.signatures.items():
            after=checked(path)
            if not os.path.samestat(before,after) or (before.st_mtime_ns,before.st_size)!=(after.st_mtime_ns,after.st_size):
                raise OSError("source changed during preference validation")

    def verify(self, row):
        try:
            meta,criteria,scope,completion=self.card(row["source"])
            prefix="UX preference" if row["key"] in UX_LABELS else "Owner preference"
            marker=f"- {prefix} {row['action']} {row['key']}={row['value']}"
            # Exact source/project and a substantive criterion beyond the typed marker.
            lines=[l.strip() for l in criteria.splitlines() if l.strip()]
            return (meta.get("project")==row["project"] and scope==row["scope"] and
                    completion==row["completion"] and lines.count(marker)==1 and
                    any(l.startswith("- ") and not l.startswith(("- UX preference ","- Owner preference ")) for l in lines)
                    and not any(l.startswith(("- UX preference ","- Owner preference ")) and l!=marker
                                and f" {row['key']}=" in l for l in lines))
        except (OSError,ValueError,TypeError,KeyError,UnicodeError,RecursionError):
            return False


def _ledger(root):
    path=root/FILE
    try:text=bounded(root,path,MAX_BYTES).decode("utf-8-sig")
    except FileNotFoundError:text=""
    if text.count(MARKER)>1:raise ValueError("ambiguous preference ledger")
    legacy,sep,new=text.partition(MARKER)
    rows=[]
    if sep:
        for line in new.splitlines():
            if not line.strip() or line.strip() in (HEADER,SEPARATOR):continue
            f=[v.strip() for v in line.strip("|").split("|")]
            if len(f)!=9:raise ValueError("invalid v2 preference record")
            stamp,project,key,value,action,source,scope,completion,support=f
            date.fromisoformat(stamp)
            if (not PROJECT.fullmatch(project) or value not in LABELS.get(key,{}) or
                    action not in ("observe","confirm","revoke") or not TASK.fullmatch(source) or
                    not SHA.fullmatch(scope) or not SHA.fullmatch(completion)):
                raise ValueError("invalid v2 preference record")
            refs=support.split(",") if support!="-" else []
            if (action=="confirm" and (len(refs)!=2 or len(set(refs))!=2 or not all(REF.fullmatch(x) for x in refs))
                    or action!="confirm" and refs):
                raise ValueError("invalid preference support")
            rows.append(dict(project=project,key=key,value=value,action=action,source=source,scope=scope,completion=completion,support=refs))
            if len(rows)>MAX_ROWS:raise ValueError("preference record limit")
    return text,legacy,rows


def source_ref(row):
    # Completion hash disambiguates repeated approvals/reopened source.
    return row["source"]+":"+hashlib.sha256((row["scope"]+row["completion"]).encode("ascii")).hexdigest()


def _state(rows,project,verified):
    states={}
    for row in rows:
        if row["project"]!=project:continue
        state=states.setdefault(row["key"],{"observations":{},"confirmed":None,"retired_sources":set(),"decisions":set()})
        action=row["action"]
        if action=="observe":
            # Same task is never counted twice, even under different scope revisions.
            if row["source"] not in state["retired_sources"]:
                state["observations"][row["source"]]=row if verified(row) else None
        elif action=="revoke":
            # Revocation remains a conservative tombstone even if its decision card
            # is later reopened; never resurrect a previously revoked preference.
            if row["source"] in state["decisions"]:continue
            state["decisions"].add(row["source"])
            state["retired_sources"].update(state["observations"])
            state["observations"].clear()
            state["confirmed"]=None
        elif action=="confirm":
            if row["source"] in state["decisions"]:continue
            state["decisions"].add(row["source"])
            state["confirmed"]=row if verified(row) else None
            # A confirmation must already have its two source observations at this
            # point in the append sequence, not acquire them retroactively.
            if not _valid_confirmation(state):state["confirmed"]=None
    return states


def _evidence(state,value):
    if any(r is None for r in state["observations"].values()):return []
    rows=list(state["observations"].values())
    if any(r["value"]!=value for r in rows):return []
    return sorted((r for r in rows if r["value"]==value),key=lambda r:r["source"])


def _valid_confirmation(state):
    row=state["confirmed"]
    if not row:return None
    evidence=_evidence(state,row["value"])
    refs={source_ref(r) for r in evidence}
    if len(evidence)<2 or not set(row["support"])<=refs or row["source"] in {r["source"] for r in evidence}:
        return None
    return row


def _legacy(legacy,project,sources):
    # Keep existing four communication keys separate from UX. Only an exact
    # current owner decision marker validates a legacy confirmed record; old
    # vague observations are never automatically promoted.
    values={}
    for line in legacy.splitlines():
        f=[s.strip() for s in line.strip("|").split("|")]
        if len(f)!=6:continue
        _,area,key,value,action,source=f
        if area!=project or value not in LEGACY_LABELS.get(key,{}) or not TASK.fullmatch(source):continue
        if action=="revoke":values.pop(key,None)
        elif action=="confirm":
            values.pop(key,None)
            try:
                _,_,scope,completion=sources.card(source)
                row=dict(project=project,key=key,value=value,action=action,source=source,scope=scope,completion=completion)
                if sources.verify(row):values[key]=value
            except (OSError,ValueError,TypeError,KeyError):pass
    return values


def read(root,project,*,include_ux=True):
    empty={"confirmed":[],"suggestions":[]}
    if not isinstance(project,str) or not PROJECT.fullmatch(project):return empty
    try:
        _,legacy,rows=_ledger(Path(root).absolute())
        local=[r for r in rows if r["project"]==project and (include_ux or r["key"] not in UX_LABELS)]
        if len(local)>MAX_PROJECT_ROWS:raise ValueError("project preference limit")
        sources=Sources(root)
        old=_legacy(legacy,project,sources)
        state=_state(local,project,sources.verify)
        sources.finish()
        confirmed=[];suggestions=[];conflicts=[]
        for key in LABELS:
            if key in UX_LABELS and not include_ux:continue
            if key not in state:
                if key in old:confirmed.append(LABELS[key][old[key]])
                continue
            valid_values={r["value"] for r in state[key]["observations"].values() if r is not None}
            if len(valid_values)>1:
                conflicts.append(" / ".join(LABELS[key][v] for v in sorted(valid_values)))
                continue
            value=_valid_confirmation(state[key])
            if value:confirmed.append(LABELS[key][value["value"]]);continue
            evidence=next(((v,_evidence(state[key],v)) for v in LABELS[key] if len(_evidence(state[key],v))>=2),None)
            if evidence:
                v,proof=evidence
                suggestions.append(LABELS[key][v]+" ("+", ".join(r["source"] for r in proof[:2])+")")
        result={"confirmed":confirmed[:6],"suggestions":suggestions[:4]}
        if conflicts:result["conflicts"]=conflicts[:2]
        return result
    except (OSError,ValueError,TypeError,KeyError,UnicodeError,RecursionError):
        return empty


def update(root, project, key, value, status, source, *, reference=None):
    if (value not in UX_LABELS.get(key,{}) or status not in ("observe","confirm","revoke")
            or not PROJECT.fullmatch(project) or not TASK.fullmatch(source)
            or not isinstance(reference,str) or not REF.fullmatch(reference)):
        raise ValueError("UX record requires exact project, controlled value, task and current approved --ref")
    root=Path(root).absolute()
    path=root/FILE
    # Existing store only; create its ordinary local directories for first use.
    for directory in (root/"knowledge",path.parent):
        try:checked(directory,True)
        except FileNotFoundError:directory.mkdir();checked(directory,True)
    with pinned(root,path),exclusive(path.with_suffix(".lock")):
        text,_,rows=_ledger(root)
        local=[r for r in rows if r["project"]==project]
        if len(rows)>=MAX_ROWS or len(local)>=MAX_PROJECT_ROWS:raise ValueError("preference ledger needs owner review")
        sources=Sources(root)
        _,_,scope,completion=sources.card(source)
        if reference!=source+":"+scope:raise ValueError("source reference is stale")
        row=dict(project=project,key=key,value=value,action=status,source=source,scope=scope,completion=completion,support=[])
        if not sources.verify(row):raise ValueError("source lacks exact approved preference criterion")
        state=_state(local,project,sources.verify).get(key,{"observations":{},"confirmed":None,"retired_sources":set(),"decisions":set()})
        if status=="observe" and source in state["retired_sources"]:
            raise ValueError("revoked source cannot be replayed; use new genuine evidence")
        if status!="observe" and source in state["decisions"]:
            if rows and rows[-1]["source"]==source and rows[-1]["action"]==status and rows[-1]["key"]==key and rows[-1]["value"]==value and rows[-1]["scope"]==scope and rows[-1]["completion"]==completion:
                return
            raise ValueError("owner decision source already used")
        if status=="confirm":
            evidence=_evidence(state,value)
            if len(evidence)<2 or source in {r["source"] for r in evidence}:
                raise ValueError("owner confirmation requires two distinct current observations and separate decision")
            row["support"]=[source_ref(r) for r in evidence[:2]]
        sources.finish()
        if row in rows:return
        if not text:text="---\nupdated: "+date.today().isoformat()+"\n---\n# Owner preferences\n"
        if MARKER not in text:text=text.rstrip()+"\n\n"+MARKER+"\n"+HEADER+"\n"+SEPARATOR+"\n"
        text=re.sub(r"(?m)^updated: .*","updated: "+date.today().isoformat(),text)
        fields=[date.today().isoformat(),project,key,value,status,source,scope,completion,",".join(row["support"]) or "-"]
        output=text.rstrip()+"\n| "+" | ".join(fields)+" |\n"
        if len(output.encode("utf-8"))>MAX_BYTES:raise ValueError("preference ledger size limit")
        fd,tmp=tempfile.mkstemp(dir=path.parent,prefix="owner-format.",suffix=".tmp")
        temporary=Path(tmp)
        try:
            with os.fdopen(fd,"wb") as stream:
                stream.write(output.encode("utf-8"));stream.flush();os.fsync(stream.fileno())
            checked(temporary)
            hubio.replace_with_retry(temporary,path)
        finally:
            temporary.unlink(missing_ok=True)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("status",choices=["observe","confirm","revoke"])
    parser.add_argument("key",choices=UX_LABELS)
    parser.add_argument("value")
    parser.add_argument("--source",required=True)
    parser.add_argument("--project",required=True)
    parser.add_argument("--ref",required=True,help="exact source task:approved scope; confirm/revoke require explicit owner decision in criteria")
    args=parser.parse_args()
    try:update(Path(__file__).resolve().parents[1],args.project,args.key,args.value,args.status,args.source,reference=args.ref)
    except (ValueError,OSError) as error:parser.exit(2,str(error)+"\n")
