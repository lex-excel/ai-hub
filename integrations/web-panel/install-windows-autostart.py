"""Install a per-user Windows scheduled task for a local web-panel runtime."""
import argparse
import csv
import datetime as dt
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

TASK = "AI-Hub web-panel"
NS = "http://schemas.microsoft.com/windows/2004/02/mit/task"

def task_xml(root, runtime, pythonw, sid, port=8765, start=None):
    ET.register_namespace("", NS)
    def add(parent, name, value=None, **attrs):
        node = ET.SubElement(parent, "{%s}%s" % (NS, name), attrs)
        node.text = value
        return node
    task = ET.Element("{%s}Task" % NS, version="1.2")
    info = add(task, "RegistrationInfo")
    add(info, "Description", "Local read-only AI-Hub web panel; recover every minute while signed in.")
    triggers = add(task, "Triggers")
    time = add(triggers, "TimeTrigger")
    rep = add(time, "Repetition")
    add(rep, "Interval", "PT1M")
    add(time, "StartBoundary", (start or (dt.datetime.now()+dt.timedelta(minutes=1))).isoformat(timespec="seconds"))
    add(time, "Enabled", "true")
    logon = add(triggers, "LogonTrigger")
    add(logon, "Enabled", "true")
    add(logon, "UserId", sid)
    principals = add(task, "Principals")
    principal = add(principals, "Principal", id="Owner")
    add(principal, "UserId", sid)
    add(principal, "LogonType", "InteractiveToken")
    add(principal, "RunLevel", "LeastPrivilege")
    settings = add(task, "Settings")
    for k,v in {
        "MultipleInstancesPolicy":"IgnoreNew",
        "DisallowStartIfOnBatteries":"false",
        "StopIfGoingOnBatteries":"false",
        "AllowHardTerminate":"true",
        "StartWhenAvailable":"true",
        "AllowStartOnDemand":"true",
        "Enabled":"true",
        "ExecutionTimeLimit":"PT0S",
    }.items(): add(settings,k,v)
    actions=add(task,"Actions",Context="Owner")
    exe=add(actions,"Exec")
    add(exe,"Command",str(pythonw))
    add(exe,"Arguments",subprocess.list2cmdline(["-B",str(runtime/"server.py"),"--root",str(root),"--port",str(port)]))
    add(exe,"WorkingDirectory",str(runtime))
    return ET.tostring(task,encoding="utf-16",xml_declaration=True)

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--root",required=True,type=Path)
    ap.add_argument("--runtime",type=Path,default=Path(__file__).resolve().parent)
    ap.add_argument("--port",type=int,default=8765)
    a=ap.parse_args()
    if os.name!="nt": ap.error("Windows only")
    runtime=a.runtime.resolve(strict=True)
    root=a.root.resolve(strict=True)
    pythonw=Path(sys.executable).with_name("pythonw.exe")
    if not pythonw.is_file() or not (runtime/"server.py").is_file() or not (runtime/"public/index.html").is_file() or not (root/"AGENTS.md").is_file():
        ap.error("Pythonw, runtime or AI-Hub root missing")
    raw=subprocess.check_output(["whoami.exe","/user","/fo","csv","/nh"]).decode("oem")
    sid=next(csv.reader(raw.splitlines()))[1]
    # Do not replace any existing scheduled task automatically.
    if subprocess.run(["schtasks.exe","/Query","/TN",TASK],capture_output=True).returncode==0:
        ap.error("Task already exists; inspect it before replacing")
    with tempfile.TemporaryDirectory(prefix="aihub-panel-") as tmp:
        xml=Path(tmp)/"task.xml"
        xml.write_bytes(task_xml(root,runtime,pythonw,sid,a.port))
        subprocess.run(["schtasks.exe","/Create","/TN",TASK,"/XML",str(xml)],check=True)
    subprocess.run(["schtasks.exe","/Run","/TN",TASK],check=True)

if __name__=="__main__": main()
