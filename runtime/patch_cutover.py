# -*- coding: utf-8 -*-
"""arcus 切換上線：
①server.py 啟動指令：拿掉 --dangerously-skip-permissions，換上 deny 設定＋MCP 工具＋白名單。
②全域 settings.json：PreToolUse 清空（徹底退役工作流機械閘）。
③workflow_gate_hook.py 實體改名為 .retired（不能誤用）。
全程備份＋py_compile 還原保護。"""
import os, sys, json, shutil, py_compile

RT = '/home/yuchi/.claude/openspec/changes/arcus/runtime'
SRV = os.path.join(RT, 'server.py')
SETTINGS = '/home/yuchi/.claude/settings.json'
GATE = os.path.join(RT, 'workflow_gate_hook.py')


def _read(p):
    with open(p, 'r', encoding='utf-8') as f:
        return f.read()


def _write(p, s):
    with open(p, 'w', encoding='utf-8') as f:
        f.write(s)


# ── ① server.py 啟動指令 ──
srv = _read(SRV)
OLD = 'f\'--dangerously-skip-permissions {_NO_SUBAGENTS}--system-prompt "$SYSP"\''
NEW = (
    'f\'--settings /home/yuchi/.claude/openspec/changes/arcus/runtime/arcus_settings.json \'\n'
    '                f\'--mcp-config /home/yuchi/.claude/openspec/changes/arcus/runtime/arcus_mcp.json --strict-mcp-config \'\n'
    '                f\'--allowedTools mcp__arcus__arcus_do {_NO_SUBAGENTS}--system-prompt "$SYSP"\''
)
if 'arcus_mcp.json --strict-mcp-config' in srv:
    print('SRV: SKIP (已切換)')
elif OLD not in srv:
    print('SRV: ABORT 找不到原啟動片段，請人工檢查')
    sys.exit(1)
else:
    shutil.copy2(SRV, SRV + '.bak.cutover')
    _write(SRV, srv.replace(OLD, NEW, 1))
    try:
        py_compile.compile(SRV, doraise=True)
        print('SRV: PATCHED + py_compile PASS')
    except py_compile.PyCompileError as e:
        shutil.copy2(SRV + '.bak.cutover', SRV)
        print('SRV: FAIL 已還原 ->', e)
        sys.exit(1)

# ── ② 全域 settings.json：退役機械閘 ──
data = json.loads(_read(SETTINGS))
pre = (data.get('hooks') or {}).get('PreToolUse')
if pre:
    shutil.copy2(SETTINGS, SETTINGS + '.bak.cutover')
    data['hooks']['PreToolUse'] = []
    _write(SETTINGS, json.dumps(data, ensure_ascii=False, indent=2) + '\n')
    print('SETTINGS: PreToolUse 已清空（機械閘退役）')
else:
    print('SETTINGS: SKIP (PreToolUse 已空)')

# ── ③ gate 檔改名 ──
if os.path.exists(GATE):
    os.rename(GATE, GATE + '.retired')
    print('GATE: 已改名 workflow_gate_hook.py.retired')
else:
    print('GATE: SKIP (已改名或不存在)')

print('CUTOVER: DONE')
