"""Scan staged and non-ignored worktree files without printing secret values."""
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
def git(*args):
    return subprocess.run(["git",*args],cwd=ROOT,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,check=False).stdout

def names(raw):
    return [os.fsdecode(x) for x in raw.split(b"\0") if x]

secrets=[]
env=ROOT/".env"
if env.is_file():
    for line in env.read_text(encoding="utf-8-sig").splitlines():
        name,sep,value=line.partition("=")
        value=value.strip().strip('"').strip("'")
        if sep and name.strip() in {"TMS_API_KEY","OPERATOR_TOKEN"} and len(value)>=12:
            secrets.append(value.encode())

patterns=[re.compile(rb"AKIA[0-9A-Z]{16}"),re.compile(rb"(?:sk|rk)-(?:proj-)?[A-Za-z0-9_-]{24,}"),re.compile(rb"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----")]
findings=[]
def inspect(label,path,content):
    if any(secret in content for secret in secrets) or any(pattern.search(content) for pattern in patterns):
        findings.append((label,path))

paths=sorted(set(names(git("ls-files","--cached","--others","--exclude-standard","-z"))))
staged=names(git("diff","--cached","--name-only","--diff-filter=ACMRT","-z"))
for path in paths:
    full=ROOT/path
    if full.is_file() and full.stat().st_size<=10_000_000:inspect("worktree",path,full.read_bytes())
for path in staged:
    data=git("show",f":{path}")
    if len(data)<=10_000_000:inspect("staged",path,data)
print(f"Scanned {len(paths)} worktree paths and {len(staged)} staged paths.")
if not secrets:print("Configured local secrets were not available for exact-value comparison.")
if findings:
    for label,path in findings:print(f"Potential credential match: {label}: {path}")
    sys.exit(1)
print("No configured-secret or selected-pattern matches found. This is not a comprehensive secret audit.")
