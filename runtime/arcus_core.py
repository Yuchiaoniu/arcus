# -*- coding: utf-8 -*-
# ⇢ 維護入口：完整功能地圖與修改狀態機見同目錄 arcus_workspace.md（第一輪先完整讀那份）
"""
arcus_core.py — Arcus 後端核心（四支合體，單檔零互相 import）
====================================================================
使用者指示（走甲）：不要 import、不要子行程、全部合併為一個檔。
本檔把原本核心 .py 的函式體搬進同一個模組，去掉它們之間的
互相 import，命名衝突逐一收斂。

現行來源（2026-07-12 合併；2026-07-13 移除已掏空的第三、四群殘留，見下方「已移除」）：
  1. write_log.py       中央 log 產生器（JSONL 原子追加、永不拋例外）
  2. context_meter.py   est_tokens 估算（中日韓×0.6＋其餘÷4）
  3. smart_brake.py     判官 turn_review／build_turn_review（斷點煞車機制已移除）
  4. arcus_hooks.py     before_prompt_hook／after_response_hook 等伺服器掛鉤
另含跨檔基礎設施：紀錄檔封存（archive_token_log_*）與結構地圖（generate_project_map）。

已移除（2026-07-13）：weight_baker.py（反向傳播 bake()）與 routing_law.py（法條層
run()／scan()）兩群，先前版本已被掏空為空白殘留、本檔無實作、server.py 也未 import。

設計原則不變：代碼（.py）＝永不改變的物理定律。本檔已無 bake()，
DNA_weights.json 現為靜態快照、不再由本檔改寫。

── 函式索引表 FUNCTION_INDEX ──────────────────────────────────────────
把「每個動作 → 對應函式」列成一張表（使用者要的快取索引值＋簡易說明），
讓呼叫端知道要調用哪一個函式，直接在本檔內操作，不必翻整份原始碼。
索引內容見本檔尾端 FUNCTION_INDEX 字典（可 `python3 arcus_core.py --index` 印出）。
"""

import os
import re
import sys
import json
import math
import time
import fcntl
import base64
import hashlib
import datetime
import tempfile
import threading
import subprocess

# ── 全域路徑常數（合併自六支各自的路徑定義，去重）──────────────────────────────
_CLAUDE_HOME = os.path.expanduser("~/.claude")
CLAUDE_HOME = _CLAUDE_HOME                       # routing_law／weight_baker 舊名相容
TOOLS_DIR = os.path.dirname(os.path.abspath(__file__))
_ARCUS_PATH = TOOLS_DIR                          # arcus_hooks 舊名相容
ARCUS_DIR = TOOLS_DIR                            # context_meter 舊名相容
CHANGES = os.path.join(_CLAUDE_HOME, 'openspec', 'changes')

DNA_WEIGHTS_PATH = os.path.join(TOOLS_DIR, "DNA_weights.json")
_DNA_WEIGHTS_PATH = DNA_WEIGHTS_PATH             # arcus_hooks 舊名相容
ERROR_TENSORS_PATH = os.path.join(TOOLS_DIR, "error_tensors.json")
COURT_CASES_PATH = os.path.join(TOOLS_DIR, "court-cases.json")
PATH_INDEX_PATH = os.path.join(TOOLS_DIR, "path-index.json")
SESSION_WRITES_PATH = os.path.join(TOOLS_DIR, "session-writes.json")
PENDING_WARNINGS_PATH = os.path.join(TOOLS_DIR, "pending-warnings.json")
PATH_INJECT_CACHE_PATH = os.path.join(TOOLS_DIR, "path-inject-cache.json")
PROJECT_TREE_CACHE_PATH = os.path.join(TOOLS_DIR, "project-tree-cache.json")
LOCK_FILE = "/tmp/arcus-baker.lock"


# ══════════════════════════════════════════════════════════════════════════════
# 區塊 1／4：中央 log 產生器（原 write_log.py）
#   公開介面 write_log／read_log 保留原名，其餘檔的函式都靠這兩支。
# ══════════════════════════════════════════════════════════════════════════════

_WL_ATOMIC_LIMIT = 4096  # 原 write_log._ATOMIC_LIMIT


def _wl_now():
    """統一時間戳，精確到秒（原 write_log._now）。"""
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime())


def _wl_err_path(record_file):
    d = os.path.dirname(os.path.abspath(record_file)) or "."
    return os.path.join(d, "write_log_errors.log")


def _wl_background_error(record_file, msg):
    """背景記錯，本身也永不拋例外（原 write_log._background_error）。"""
    try:
        line = "%s\t%s\t%s\n" % (_wl_now(), record_file, msg)
        data = line.encode("utf-8", "replace")
        fd = os.open(_wl_err_path(record_file), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
        try:
            os.write(fd, data)
        finally:
            os.close(fd)
    except Exception:
        pass


def _wl_raw_append(record_file, text):
    """退化路徑：純文字 O_APPEND 單次寫落地（原 write_log._raw_append）。"""
    try:
        data = text.encode("utf-8", "replace")
        fd = os.open(record_file, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
        try:
            os.write(fd, data)
        finally:
            os.close(fd)
        return True
    except Exception:
        return False


def write_log(record_file, content):
    """把 content 以 {time, content} 一行 JSON 追加到 record_file（原 write_log.write_log）。

    併發安全（不鎖檔、O_APPEND 原子追加）、永不拋例外。
    回傳 True＝JSONL 正常落地；False＝走了退化純文字路徑（已背景記錯）。
    """
    try:
        record = {"time": _wl_now(), "content": content}
        try:
            payload = json.dumps(record, ensure_ascii=False)
        except (TypeError, ValueError):
            payload = json.dumps(record, ensure_ascii=False, default=str)

        line = payload + "\n"
        data = line.encode("utf-8", "replace")

        if len(data) > _WL_ATOMIC_LIMIT:
            _wl_background_error(
                record_file,
                "line %d bytes > atomic limit %d, interleave not guaranteed"
                % (len(data), _WL_ATOMIC_LIMIT),
            )

        fd = os.open(record_file, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
        try:
            os.write(fd, data)
        finally:
            os.close(fd)
        return True
    except Exception as e:
        ok = _wl_raw_append(record_file, "%s\t%r\n" % (_wl_now(), content))
        _wl_background_error(record_file, "write_log failed(%s): %r" % ("raw_ok" if ok else "raw_fail", e))
        return False


def read_log(record_file, limit=None):
    """讀回 JSONL 記錄檔，回傳字典串列（每筆含 time／content）（原 write_log.read_log）。

    容忍壞行；limit 給定時只回最後 limit 筆。
    """
    out = []
    try:
        with open(record_file, "r", encoding="utf-8", errors="replace") as f:
            for raw in f:
                s = raw.rstrip("\n")
                if not s.strip():
                    continue
                try:
                    obj = json.loads(s)
                    if isinstance(obj, dict) and "content" in obj:
                        out.append(obj)
                    else:
                        out.append({"time": None, "content": obj})
                except Exception:
                    out.append({"time": None, "content": s, "_broken": True})
    except FileNotFoundError:
        return []
    except Exception:
        return out
    if limit is not None and limit >= 0:
        return out[-limit:]
    return out


# arcus_hooks 舊碼以 _write_log／_read_log 別名呼叫（原 try-import 別名），保留相容。
_write_log = write_log
_read_log = read_log


# ══════════════════════════════════════════════════════════════════════════════
# 區塊 2／4：token 估算（原 context_meter.py 的 est_tokens）
# ══════════════════════════════════════════════════════════════════════════════

def est_tokens(s):
    """估算 token 數：中日韓字×0.6＋其餘字元÷4。僅供排序抓大頭，非精算。"""
    cjk = sum(1 for c in s
              if '　' <= c <= '鿿' or '＀' <= c <= '￯')
    other = len(s) - cjk
    return round(cjk * 0.6 + other / 4)


# ══════════════════════════════════════════════════════════════════════════════
# 共用 JSON 讀寫（原 routing_law／weight_baker 各有一份 _read_json／_write_json，
# 語義幾乎相同：統一為一份。routing_law 版無 default、weight_baker 版有 default，
# 這裡合併成「有 default 參數」的超集，向下相容兩邊呼叫。）
# ══════════════════════════════════════════════════════════════════════════════

def _read_json(path, default=None):
    """讀取 JSON 檔，失敗時返回 default（預設 None，相容 routing_law 舊呼叫）。"""
    try:
        with open(path, encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return default


def _write_json(path, data):
    """寫入 JSON 檔（合併 routing_law／weight_baker 兩版，吞例外不害主流程）。"""
    try:
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


# ══════════════════════════════════════════════════════════════════════════════
# 區塊 3／4：判官（原 smart_brake.py）
#   現行只保留判官 turn_review／build_turn_review；斷點煞車 mark_turn_start／
#   read_checkpoint／run_smart_brake 已於先前版本移除，本群無煞車實作。
# ══════════════════════════════════════════════════════════════════════════════

TOOL_THRESHOLD_N = 15
REPEAT_TARGET_MIN = 2
TRACE_READ_ROUNDS = 5
ELAPSED_THRESHOLD_S = 240
VOLUME_THRESHOLD_CH = 40000
OPUS_MODEL = "claude-opus-4-8"

TURN_START_FILE = ".smart_brake_turn_start"
STATE_FILE = ".smart_brake_state.json"
CHECKPOINT_FILE = "CHECKPOINT.md"
ACTION_TRACE_FILE = "action_trace.md"
PENDING_FILE = "pending_suggestions.md"
CHECKPOINT_JSONL = "CHECKPOINT.jsonl"
ACTION_TRACE_JSONL = "action_trace.jsonl"
PENDING_JSONL = "pending_suggestions.jsonl"

JUDGE_INTERVAL_DEFAULT = 1
TURN_COUNTER_KEY = "turn_counter"
JUDGE_INTERVAL_KEY = "judge_interval"


def _ev_name(ev):
    return ev.get('name', ev.get('tool', '?'))


def _ev_input(ev):
    inp = ev.get('input', ev.get('content', ''))
    if isinstance(inp, dict) and inp:
        return inp
    if not inp:
        inp = ev.get('summary', '')
    return inp if isinstance(inp, dict) else {'_raw': inp}


def _ev_result(ev):
    r = ev.get('result', '')
    return str(r) if r else ''


















def _load_state(project_path):
    try:
        with open(os.path.join(project_path, STATE_FILE), encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return {}


def _save_state(project_path, state):
    try:
        with open(os.path.join(project_path, STATE_FILE), 'w', encoding='utf-8') as f:
            json.dump(state, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print(f'[smart_brake] state 寫入失敗: {e}')




def _get_api_key():
    """回傳 (key, scheme)。scheme='apikey' 用 x-api-key；scheme='oauth' 用 Bearer。"""
    key = os.environ.get('ANTHROPIC_API_KEY', '')
    if key:
        return key, 'apikey'
    try:
        with open(os.path.join(_CLAUDE_HOME, '.credentials.json'), encoding='utf-8') as f:
            creds = json.load(f)
        oauth = creds.get('claudeAiOauth') or {}
        tok = oauth.get('accessToken') or creds.get('claudeAiOauthToken')
        if tok:
            return tok, 'oauth'
        apikey = creds.get('apiKey')
        if apikey:
            return apikey, 'apikey'
    except Exception:
        pass
    return '', ''


_LAST_OPUS_ERROR = ''


def _explain_opus_error(reason):
    r = reason or ''
    if '429' in r:
        return '被 Anthropic 伺服器限流（短時間內對同一帳號呼叫太多次），已自動重試仍被擋'
    if '529' in r or 'overload' in r.lower():
        return 'Anthropic 伺服器過載，已自動重試仍未成功'
    if '權杖' in r or '401' in r:
        return '登入權杖無效或找不到，無法呼叫'
    if 'timed out' in r.lower() or 'timeout' in r.lower():
        return '呼叫逾時（超過 60 秒沒回應），已自動重試仍未成功'
    return r or '未知原因'


def _call_opus(prompt, max_tokens=1024):
    """呼叫 opus 產生判官分析（走 claude --print --model opus 子行程管道）。"""
    global _LAST_OPUS_ERROR
    _LAST_OPUS_ERROR = ''
    import subprocess as _sp
    import tempfile as _tf
    import time as _time
    tmp_path = None
    last_err = ''
    try:
        with _tf.NamedTemporaryFile(
            mode='w', suffix='.txt', encoding='utf-8', delete=False
        ) as f:
            f.write(prompt)
            tmp_path = f.name
        script = (
            'source ~/.nvm/nvm.sh 2>/dev/null; '
            f'cat "{tmp_path}" | claude --print --model opus --dangerously-skip-permissions'
        )
        env = dict(os.environ)
        env['CLAUDE_SUBPROCESS'] = '1'
        env['PYTHONIOENCODING'] = 'utf-8'
        for attempt in range(3):
            if attempt:
                _time.sleep(3 * attempt)
            try:
                proc = _sp.run(
                    ['bash', '-lc', script],
                    stdout=_sp.PIPE, stderr=_sp.STDOUT,
                    text=True, encoding='utf-8', errors='replace',
                    env=env, timeout=120,
                )
                out = (proc.stdout or '').strip()
                if proc.returncode == 0 and out:
                    return out
                last_err = f'子行程回傳碼 {proc.returncode}；輸出：{out[:200] or "空"}'
            except _sp.TimeoutExpired:
                last_err = '呼叫逾時（claude --print 超過 120 秒沒回應）'
            except Exception as e:
                last_err = str(e)
    finally:
        if tmp_path:
            try:
                os.unlink(tmp_path)
            except Exception:
                pass
    _LAST_OPUS_ERROR = last_err
    print(f'[smart_brake] opus 子行程呼叫失敗（已重試 3 次）: {last_err}')
    return None


def _tool_digest(tool_events, limit=40):
    out = []
    for ev in (tool_events or [])[:limit]:
        name = _ev_name(ev)
        inp = _ev_input(ev)
        s = inp.get('_raw') if set(inp.keys()) == {'_raw'} else json.dumps(inp, ensure_ascii=False)
        res = _ev_result(ev)
        line = f"- {name}: {str(s)[:200]}"
        if res:
            line += f"\n    → 結果: {res[:300]}"
        out.append(line)
    return '\n'.join(out)














def _short_summary(ev):
    name = _ev_name(ev)
    inp = _ev_input(ev)
    if name == 'Bash':
        what = str(inp.get('command', inp.get('_raw', '')))
    elif name in ('Read', 'Write', 'Edit', 'NotebookEdit'):
        what = str(inp.get('file_path', ''))
    elif name == 'Grep':
        what = str(inp.get('pattern', ''))
    elif name == 'Skill':
        what = str(inp.get('command', inp.get('skill', inp.get('_raw', ''))))
    else:
        what = inp.get('_raw') if set(inp.keys()) == {'_raw'} else json.dumps(inp, ensure_ascii=False)
        what = str(what)
    what = re.sub(r'\s+', ' ', what).strip()
    if len(what) > 90:
        what = what[:90] + '…'
    res = _ev_result(ev)
    if res:
        res1 = re.sub(r'\s+', ' ', res).strip()
        if res1:
            what += ' → ' + (res1[:70] + ('…' if len(res1) > 70 else ''))
    return what


def build_turn_report(user_msg, tool_events, token_stats, round_notes=None):
    """把本輪逐工具的時間／token 拆帳成可讀報表（純 Python，永遠可生）。"""
    tool_events = tool_events or []
    round_notes = round_notes or {}
    n = len(tool_events)
    ts = token_stats or {}
    total_out = ts.get('output_tokens', 0)
    total_in = ts.get('input_tokens', 0)
    cache_r = ts.get('cache_read_input_tokens', 0)
    cost = ts.get('cost', 0) or 0
    dur_s = (ts.get('duration_ms', 0) or 0) / 1000.0
    rounds = sorted({ev.get('round') for ev in tool_events if ev.get('round') is not None})
    tool_rounds = len(rounds)
    round_start = {}
    for _r, _note in round_notes.items():
        if isinstance(_r, int) and isinstance((_note or {}).get('t'), (int, float)):
            round_start[_r] = _note['t']
    for _ev in tool_events:
        _r, _t0 = _ev.get('round'), _ev.get('t')
        if isinstance(_r, int) and isinstance(_t0, (int, float)):
            round_start.setdefault(_r, _t0)
    _note_rounds = [r for r in round_notes if isinstance(r, int)]
    max_r = max(list(rounds) + _note_rounds) if (rounds or _note_rounds) else 0
    r_cnt = (max_r if max_r else '-')

    def _round_dur(r):
        t0 = round_start.get(r)
        if not isinstance(t0, (int, float)):
            return None
        laters = [round_start[x] for x in round_start if x > r]
        end = min(laters) if laters else (dur_s if dur_s else None)
        if not isinstance(end, (int, float)) or end < t0:
            return None
        return end - t0

    head = (f"## 📊 本輪工作明細（時間與花費拆帳）\n"
            f"總計：工具 {n} 次 · 回合 {r_cnt}（其中 {tool_rounds} 個回合動了工具） · "
            f"產出 {total_out} tok（輸入 {total_in}／快取讀 {cache_r}） · "
            f"耗時 {dur_s:.1f}s · ${cost:.4f}\n")
    if n == 0:
        think_rows = []
        for _r in sorted(x for x in round_notes if isinstance(x, int)):
            _note = round_notes.get(_r) or {}
            _think = re.sub(r'\s+', ' ', str(_note.get('thinking', ''))).strip()
            if _think:
                think_rows.append(f"  · R{_r} 🧠思考：" + _think[:80] + ('…' if len(_think) > 80 else ''))
        if think_rows:
            return (head + "\n（本輪未呼叫任何工具，純對話回覆；以下為各回合思考草稿）\n"
                    + "\n".join(think_rows))
        return head + "\n（本輪未呼叫任何工具，純對話回覆。）"
    lines = ["", "  #  回合  工具        起始     耗時    做了什麼",
             "  ─  ──  ──────────  ───────  ──────  ────────────────────────"]

    def _tool_row(idx, rd, ev):
        name = _ev_name(ev)
        rd_s = f"R{rd}" if rd is not None else "-"
        t0 = ev.get('t')
        t0_s = f"+{t0:.1f}s" if isinstance(t0, (int, float)) else "-"
        du = ev.get('dur')
        du_s = f"{du:.1f}s" if isinstance(du, (int, float)) else "-"
        return f"  {idx:<2} {rd_s:<3} {name:<10}  {t0_s:<7}  {du_s:<6}  {_short_summary(ev)}"

    by_round = {}
    for ev in tool_events:
        by_round.setdefault(ev.get('round'), []).append(ev)
    i = 0
    for r in range(1, max_r + 1):
        evs = by_round.get(r) or []
        if evs:
            for ev in evs:
                i += 1
                lines.append(_tool_row(i, r, ev))
        else:
            note = round_notes.get(r) or {}
            t0 = note.get('t')
            t0_s = f"+{t0:.1f}s" if isinstance(t0, (int, float)) else "-"
            du = _round_dur(r)
            du_s = f"{du:.1f}s" if isinstance(du, (int, float)) else "-"
            txt = re.sub(r'\s+', ' ', str(note.get('text', ''))).strip()
            think = re.sub(r'\s+', ' ', str(note.get('thinking', ''))).strip()
            if txt:
                what = txt[:60] + ('…' if len(txt) > 60 else '')
            elif think:
                what = '🧠思考：' + think[:60] + ('…' if len(think) > 60 else '')
            elif note.get('had_thinking'):
                what = '（工具間思考步驟：命令列未提供思考明文，僅回簽章）'
            else:
                what = '（這一回合只思考、沒有輸出文字，也沒有呼叫工具）'
            lines.append(f"  ·  R{r:<2} {'（只思考）':<10}  {t0_s:<7}  {du_s:<6}  {what}")
    for ev in by_round.get(None, []):
        i += 1
        lines.append(_tool_row(i, None, ev))
    per_round = {}
    for ev in tool_events:
        rd = ev.get('round')
        ot = ev.get('out_tokens')
        if rd is not None and isinstance(ot, (int, float)):
            per_round[rd] = ot
    if per_round:
        seg = ' / '.join(f"R{r}:{per_round[r]}tok" for r in sorted(per_round))
        lines.append("")
        lines.append(f"各回合產出：{seg}")
    return head + '\n'.join(lines)


def _bump_turn_counter(project_path):
    st = _load_state(project_path)
    n = int(st.get(TURN_COUNTER_KEY, 0)) + 1
    st[TURN_COUNTER_KEY] = n
    _save_state(project_path, st)
    return n


def get_judge_interval(project_path):
    st = _load_state(project_path)
    try:
        return max(1, int(st.get(JUDGE_INTERVAL_KEY, JUDGE_INTERVAL_DEFAULT)))
    except Exception:
        return JUDGE_INTERVAL_DEFAULT


def set_judge_interval(project_path, n):
    st = _load_state(project_path)
    st[JUDGE_INTERVAL_KEY] = max(1, int(n))
    _save_state(project_path, st)
    return st[JUDGE_INTERVAL_KEY]


def _read_tail_chars(path, n):
    try:
        with open(path, encoding='utf-8', errors='replace') as f:
            data = f.read()
        return data[-n:] if len(data) > n else data
    except OSError:
        return ''


def _pending_jsonl_tail(project_path, n):
    recs = read_log(os.path.join(project_path, PENDING_JSONL))
    if not recs:
        return ''
    blocks = []
    for rec in recs:
        content = rec.get('content')
        if not isinstance(content, dict):
            continue
        turn = content.get('turn', '?')
        ts = rec.get('time', '')
        status = content.get('status', '待審')
        secs = content.get('sections', {}) or {}
        parts = [f'### {title}\n{body}' for title, body in secs.items() if body]
        if not parts:
            continue
        blocks.append(f'## 第 {turn} 輪 · {ts} · 狀態：{status}\n\n' + '\n\n'.join(parts))
    text = '\n\n---\n'.join(blocks)
    return text[-n:] if len(text) > n else text


def _build_known_context(project_path):
    """§60：組「判官已知脈絡」——已記錄的待審建議＋已知陷阱，餵給判官避免重講舊帳。"""
    if not project_path:
        return ''
    pend_md = _read_tail_chars(os.path.join(project_path, PENDING_FILE), 3500)
    pend_new = _pending_jsonl_tail(project_path, 3500)
    pend = (pend_md + ('\n' if pend_md and pend_new else '') + pend_new)
    traps = _read_tail_chars(os.path.join(project_path, '陷阱表.md'), 2000)
    if not pend and not traps:
        return ''
    block = ('\n【判官已知脈絡——以下為「已經記錄、視為已知」，不要重複提出實質相同的東西】\n')
    if pend:
        block += (f'▼ 已在待審清單 pending_suggestions.md（等人工審核，已提過就別再提）：\n{pend}\n')
    if traps:
        block += (f'▼ 已在陷阱表.md（已知的坑，別再當新發現重講）：\n{traps}\n')
    return block


def _advisory_judge(user_msg, tool_events, token_stats, project_path=None):
    """opus 判官（優化建議產生器）。opus 不可用時回傳降級提示，不阻斷報表。"""
    digest = _tool_digest(tool_events, limit=40)
    ts = token_stats or {}
    known = _build_known_context(project_path)
    prompt = f"""你是 Arcus 工具使用審查官暨優化建議產生器。審視主對話這一輪的工具使用，
給出精簡、可執行的評估。禁止空話。
{known}
本輪使用者請求：
{(user_msg or '')[:600]}

本輪工具呼叫（共 {len(tool_events or [])} 次；產出 {ts.get('output_tokens',0)} tok／耗時 {(ts.get('duration_ms',0) or 0)/1000:.1f}s）：
{digest}

用字要求：一律白話文，避免專業術語，絕對不使用英文縮寫；非用專有名詞不可時，第一次出現須用括號補白話解釋。禁止假設讀者懂專案內部黑話。凡是牽涉數值的地方，一律直接給實際數字。
只輸出 Markdown，五段、每段至多 3 條，務必具體、用真實數字：
## 本輪最花時間與花費的地方
（先做一次統合：這一整輪裡，哪一個回合、哪一次工具呼叫花掉最多時間或最多 token？用真實數字點名。接著解釋為什麼。最後給一個具體、能馬上做的解方。）
## 合理性
（這輪工具使用合不合理？有無重複／可省的呼叫？一句判定＋理由）
## 可預先完成的工作
（哪些呼叫其實可由腳本或快取一次做好；點名具體指令／檔）
## 建議新增
（建議新增什麼 pre-prompt 規則、或什麼快取檔／memory.md 條目。若與已知脈絡實質相同一律跳過；與已知全部重複就寫「無新增（既有待審已涵蓋）」）
## 框外發現
（跳出上述：這 N 輪有沒有任何可被機制化的重複模式？排除已知脈絡已提過的；真的沒有全新的才寫「無」）"""
    body = _call_opus(prompt, max_tokens=700)
    if not body:
        why = _explain_opus_error(_LAST_OPUS_ERROR)
        return (f"## 判官\n（這一輪判官分析暫時產不出來，原因：{why}。"
                f"上面的工作明細照常提供；下次判官到期時會再試一次。）")
    return body.strip()


def _extract_section(md, title):
    out = []
    capturing = False
    for ln in (md or '').splitlines():
        if ln.strip().startswith('## '):
            if capturing:
                break
            capturing = (ln.strip() == f'## {title}')
            continue
        if capturing:
            out.append(ln)
    return '\n'.join(out).strip()


def _log_pending_suggestions(project_path, advisory, turn_n):
    """§24.3 人工閘：把判官的『建議新增／框外發現』寫進待審清單，只記錄不自動生效。"""
    if not advisory:
        return
    parts = []
    for title in ('建議新增', '框外發現'):
        sec = _extract_section(advisory, title)
        if sec and sec.strip() not in ('無', '（無）', '(無)'):
            parts.append(f'### {title}\n{sec}')
    if not parts:
        return
    sections = {}
    for title in ('建議新增', '框外發現'):
        sec = _extract_section(advisory, title)
        if sec and sec.strip() not in ('無', '（無）', '(無)'):
            sections[title] = sec
    content = {
        'kind': 'pending_suggestion',
        'turn': turn_n, 'status': '待審', 'sections': sections,
    }
    write_log(os.path.join(project_path, PENDING_JSONL), content)


def turn_review(project_path, user_msg, response_text, tool_events, token_stats, round_notes=None):
    """一回二的第二則訊息內容：每輪工作明細（永遠生）＋到期時的 opus 判官解析。"""
    try:
        report = build_turn_report(user_msg, tool_events, token_stats, round_notes)
    except Exception as e:
        print(f'[smart_brake] 體帳生成失敗: {e}')
        return ''
    try:
        n = _bump_turn_counter(project_path)
        interval = get_judge_interval(project_path)
        if n % interval == 0:
            advisory = _advisory_judge(user_msg, tool_events, token_stats, project_path)
            _log_pending_suggestions(project_path, advisory, n)
            if advisory:
                report += "\n\n" + advisory
                report += f"\n\n_（判官每 {interval} 輪一次；本輪第 {n} 輪觸發。穩定後可調回 5。）_"
        else:
            report += f"\n\n_（判官每 {interval} 輪一次；本輪第 {n} 輪，未到期。）_"
    except Exception as e:
        print(f'[smart_brake] 判官解析失敗: {e}')
    return report


# ══════════════════════════════════════════════════════════════════════════════
# 區塊 4／4：伺服器掛鉤（原 arcus_hooks.py）
#   before_prompt_hook／after_response_hook 及其依賴的地圖／log／token 工具。
#   原本靠 import smart_brake／symbol_index／context_meter／write_log，
#   合併後改成呼叫本檔同層函式，例如：
#     _smart_brake_judge.turn_review → turn_review
# ══════════════════════════════════════════════════════════════════════════════


# ──────────────────────────────────────────────────────────────────────────────
# 同檔 symbol_index（原 symbol_index.py，併入本檔基礎設施）
# 掃描兩支活核心檔（server.py、arcus_core.py），輸出帶行號函式索引供 before_prompt_hook
# 每輪注入穩定前綴，讓下一輪開場即見「哪個函式在哪一行」。mtime＋size 雜湊快取。
# ──────────────────────────────────────────────────────────────────────────────
import re as _re_sym
import hashlib as _hashlib_sym

_SYM_CORE_DIR = os.path.dirname(os.path.abspath(__file__))
_SYM_CORE_FILES = ['server.py', 'arcus_core.py']

_SYM_DEF_RE = _re_sym.compile(r'^(\s*)(?:async\s+)?def\s+(\w+)')
_SYM_CLASS_RE = _re_sym.compile(r'^(\s*)class\s+(\w+)')

# §60：記錄檔↔寫入函式靜態對照（合併後統一指向 arcus_core.py）
_RECORD_WRITER_MAP = (
    '記錄檔↔寫入函式對照（行號見上方索引；問「哪個記錄檔由哪個函式寫」看這段，勿重跑 grep）：\n'
    '  log.md               ← arcus_core.append_log_turn（每輪整段回應文字）\n'
    '  verbose_log.md       ← arcus_core._append_verbose_turn（§59 已停用寫入、函式保留可還原）\n'
    '  verbose_states.md    ← arcus_core._trim_verbose_log（verbose 逾 20 輪裁剪搬移目標）\n'
    '  token_log.md         ← arcus_core.append_token_log（每輪 token／快取逐回合）\n'
    '  token_log_archive.md ← arcus_core.archive_token_log_if_needed（兩天自動封存）\n'
    '  pending_suggestions.md ← arcus_core._log_pending_suggestions（判官待審、人工閘）\n'
    '  judge_log.md         ← server.py chat 處理（判官落地）\n'
    '  STATE.md             ← write_state.py（外部腳本整段覆寫，非核心檔，勿手改）\n'
    '  tasks.md             ← log_task.py（外部腳本，非核心檔）'
)

_sym_cache: dict = {}  # {'k': hash_key, 'v': index_text}


def _scan_file_sym(fpath: str) -> list:
    """回傳 [(lineno, kind, name, indent)]；kind 為 'class' 或 'def'。"""
    out = []
    try:
        with open(fpath, encoding='utf-8', errors='replace') as _f:
            for _n, _line in enumerate(_f, 1):
                _m = _SYM_CLASS_RE.match(_line)
                if _m:
                    out.append((_n, 'class', _m.group(2), len(_m.group(1))))
                    continue
                _m = _SYM_DEF_RE.match(_line)
                if _m:
                    out.append((_n, 'def', _m.group(2), len(_m.group(1))))
    except OSError:
        pass
    return out


def build_symbol_index(core_dir: str = None) -> str:
    """生成兩核心檔（server.py、arcus_core.py）帶行號函式／類別索引文字；mtime＋size 雜湊快取。"""
    _cdir = core_dir or _SYM_CORE_DIR
    _stat_sig = []
    for _name in _SYM_CORE_FILES:
        _fpath = os.path.join(_cdir, _name)
        try:
            _st = os.stat(_fpath)
            _stat_sig.append((_name, _st.st_mtime, _st.st_size))
        except OSError:
            _stat_sig.append((_name, 0, 0))
    _hash_key = _hashlib_sym.md5(repr(_stat_sig).encode()).hexdigest()

    if _sym_cache.get('k') == _hash_key:
        return _sym_cache['v']

    _blocks = []
    for _name in _SYM_CORE_FILES:
        _fpath = os.path.join(_cdir, _name)
        _syms = _scan_file_sym(_fpath)
        if not _syms:
            continue
        _lines = [f'{_name}:']
        for _n, _kind, _sym, _indent in _syms:
            if _indent == 0:
                _prefix = '  '
                _tag = 'class ' if _kind == 'class' else ''
            else:
                _prefix = '    ·'
                _tag = 'class ' if _kind == 'class' else ''
            _lines.append(f'{_prefix}{_tag}{_sym}  L{_n}')
        _blocks.append('\n'.join(_lines))

    _index_text = '\n\n'.join(_blocks) if _blocks else '（無核心檔可索引）'
    _index_text = f'{_index_text}\n\n{_RECORD_WRITER_MAP}'
    _sym_cache['k'] = _hash_key
    _sym_cache['v'] = _index_text
    return _index_text

ARCUS_ARCHITECTURE = """
## Arcus 系統架構（此訊息說明你所在的運作環境）

你正在 Project Arcus 系統中運作。每次對話都是一次全新的 claude --print 呼叫，沒有原生 session 記憶。
Arcus 透過手動拼接對話歷史（最近 2 輪）和注入上下文來補償這個限制。

### 部署環境

這個 webapp 名為 **Arcus**，部署在 GCP VM（主機名稱：`forest-carbon`，外部網址：`https://forest-carbon.duckdns.org/arcus/`，內部 port：7800）。
使用者透過瀏覽器連線到這個網址，與你對話。你的每一輪回應都是 server.py 以 `claude --print` 呼叫 Claude CLI 後，把輸出透過 SSE 串流回瀏覽器顯示給使用者。

### 元件說明

**server.py**（Flask HTTP server，port 7800）
- 接收瀏覽器的 /arcus/api/chat 請求，把對話歷史 + STATE.md + tasks.md + 結構地圖拼成 prompt
- 呼叫 claude --print --output-format stream-json，以 SSE 串流方式把回應送回瀏覽器
- 維護 in-memory 對話歷史（最多 5 輪），重啟後從 log-YYYY-MM-DD.md 恢復

**arcus_core.py**（本檔案，四支合體：伺服器掛鉤＋判官(turn_review)＋log 產生器＋token 估算）
- before_prompt_hook()：注入專案結構地圖＋核心檔函式索引（其餘 step 已封存移除）
- after_response_hook()：現為無副作用空操作；判官改走 server.py → build_turn_review → turn_review
- turn_review()：每輪工作明細，到期時以 opus 判官複核

**DNA_weights.json**（靜態快照）
- 先前由 bake() 演化；本檔已移除 bake()，現不再自動改寫


### 重要限制

- 你（Claude CLI）沒有原生記憶，每次呼叫都是全新的
- 對話歷史是由 server.py 手動拼接後注入的，最近 2 輪
- 代碼（.py 檔案）＝永不改變的物理定律；本檔已移除 scan()／bake()，不再有法條層與反向傳播
""".strip()

_map_cache = {}


def _get_or_create_py_desc(fpath):
    """讀取 .py 檔說明；沒有 docstring 就掃函式/類別名稱並補上樣板。"""
    try:
        with open(fpath, encoding='utf-8', errors='replace') as f:
            lines = f.readlines()
    except OSError:
        return '（無法讀取）'
    if not lines:
        return '（空檔案）'
    i = 0
    while i < min(3, len(lines)):
        s = lines[i].strip()
        if s.startswith('#!') or ('coding' in s and s.startswith('#')):
            i += 1
        else:
            break
    if i < len(lines):
        s = lines[i].strip()
        if s.startswith('"""') or s.startswith("'''"):
            desc = s.lstrip('"\'').rstrip('"\'').strip()
            if not desc and i + 1 < len(lines):
                desc = lines[i + 1].strip().rstrip('"\'').strip()
            return desc[:80] if desc else '（docstring 為空）'
        elif s.startswith('#') and not s.startswith('#!'):
            return s.lstrip('#').strip()[:80]
    funcs, classes = [], []
    for line in lines:
        m = re.match(r'^(?:async\s+)?def\s+(\w+)', line)
        if m and not m.group(1).startswith('_'):
            funcs.append(m.group(1))
        m = re.match(r'^class\s+(\w+)', line)
        if m:
            classes.append(m.group(1))
    parts = []
    if classes:
        parts.append('類別：' + ', '.join(classes[:3]))
    if funcs:
        parts.append('函式：' + ', '.join(funcs[:5]))
    if not parts:
        return '（無說明）'
    desc = '　'.join(parts)
    template = f'"""\n{desc}\n"""\n'
    new_lines = lines[:i] + [template] + lines[i:]
    try:
        with open(fpath, 'w', encoding='utf-8') as f:
            f.writelines(new_lines)
    except OSError:
        pass
    return desc[:80]


def generate_project_map(project_path, project_name=None):
    """掃描專案目錄，生成帶路徑和說明的結構地圖文字（只展開最近 7 天異動路徑）。"""
    INCLUDE_EXT = {'.py', '.md', '.json', '.html', '.sh'}
    EXCLUDE_DIRS = {'.git', 'node_modules', '__pycache__', 'venv', '.venv', 'env'}
    file_entries = []
    for root, dirs, files in os.walk(project_path):
        dirs[:] = sorted(d for d in dirs if d not in EXCLUDE_DIRS)
        for fname in sorted(files):
            ext = os.path.splitext(fname)[1]
            if ext not in INCLUDE_EXT:
                continue
            fpath = os.path.join(root, fname)
            try:
                mtime = os.path.getmtime(fpath)
            except OSError:
                continue
            rel = os.path.relpath(fpath, project_path)
            file_entries.append((rel, mtime))
    hash_key = hashlib.md5(
        json.dumps(file_entries, ensure_ascii=False).encode()
    ).hexdigest()
    if project_path in _map_cache and _map_cache[project_path][0] == hash_key:
        return _map_cache[project_path][1]
    recent_threshold = time.time() - 7 * 24 * 3600
    lines = []
    for rel, mtime in file_entries:
        fpath = os.path.join(project_path, rel)
        ext = os.path.splitext(rel)[1]
        is_recent = mtime >= recent_threshold
        if is_recent:
            if ext == '.py':
                desc = _get_or_create_py_desc(fpath)
            elif ext == '.md':
                desc = '（無說明）'
                try:
                    with open(fpath, encoding='utf-8', errors='replace') as f:
                        for line in f:
                            s = line.strip()
                            if s:
                                desc = (s.lstrip('#').strip())[:80]
                                break
                except OSError:
                    desc = '（無法讀取）'
            else:
                desc = '（無說明）'
            lines.append(f'★ {rel:<43} → {desc}')
        else:
            lines.append(f'  {rel}')
    if not lines:
        map_text = '（目錄為空或無符合的檔案）'
    else:
        header = f'根目錄：{project_path}'
        if project_name:
            header = f'專案：{project_name}　{header}'
        map_text = header + '\n\n' + '\n'.join(lines)
    _map_cache[project_path] = (hash_key, map_text)
    return map_text


def build_turn_review(project, project_path, user_msg, response_text, tool_events, token_stats, round_notes=None):
    """一回二第二則訊息內容：委派本檔 turn_review。失敗回空字串，不影響主回覆。"""
    try:
        return turn_review(
            project_path, user_msg, response_text, tool_events or [], token_stats or {}, round_notes or {}
        ) or ''
    except Exception as e:
        print(f'[smart_brake] build_turn_review 失敗: {e}')
        return f'## 判官\n（判官這輪失敗，原因：{e}）'


def read_utf8(path, limit=8000):
    """讀取 UTF-8 檔案，最多 limit 字元，不存在時返回空字串。"""
    if not os.path.exists(path):
        return ''
    with open(path, encoding='utf-8', errors='replace') as f:
        return f.read(limit)


def read_utf8_tail(path, limit=50000):
    """讀取檔案末尾 limit bytes（適合 append-only logs）。"""
    if not os.path.exists(path):
        return ''
    size = os.path.getsize(path)
    with open(path, 'rb') as f:
        if size > limit:
            f.seek(-limit, 2)
        data = f.read(limit)
    return data.decode('utf-8', errors='replace')








def step2_scene_collapse(project_path):
    """Step 2 幾何場景張量塌縮：生成專案結構地圖。"""
    if not project_path:
        return ''
    try:
        return generate_project_map(project_path)
    except Exception:
        return ''










def _today_log_path(project_path):
    return os.path.join(project_path, 'log.md')


def _today_log_jsonl_path(project_path):
    return os.path.join(project_path, 'log.jsonl')


def _jsonl_turns_to_display(records):
    turns = []
    for rec in records or []:
        c = rec.get('content')
        if not isinstance(c, dict):
            continue
        if c.get('role_turn') != 'chat':
            if 'user' not in c or 'bot' not in c:
                continue
        user_text = c.get('user')
        bot_text = c.get('bot')
        if user_text is None or bot_text is None:
            continue
        ts = c.get('ts') or rec.get('time') or ''
        turns.append({'user': user_text, 'bot': bot_text, 'time': ts})
    return turns


def _parse_log_turns(content, n=8):
    turns = []
    parts = re.split(r'\n(?=## \d{4}-\d{2}-\d{2} \d{2}:\d{2})', content)
    for part in parts:
        part = part.strip()
        if not part:
            continue
        tm = re.match(r'^## (\d{4}-\d{2}-\d{2} \d{2}:\d{2})', part)
        timestamp = tm.group(1) if tm else ''
        um = re.search(r'\*\*使用者\*\*：(.+?)(?=\*\*Claude\*\*：|\Z)', part, re.DOTALL)
        cm = re.search(r'\*\*Claude\*\*：(.+)', part, re.DOTALL)
        if um and cm:
            user_text = um.group(1).strip()
            bot_text = re.sub(r'\n+---\s*$', '', cm.group(1)).strip()
            turns.append({'user': user_text, 'bot': bot_text, 'time': timestamp})
    return turns[-n:] if len(turns) > n else turns


def read_log_for_display(project_path, n=10):
    """讀取最近 n 輪對話供前端顯示（雙來源合併：舊 log.md ＋ 新 log.jsonl）。"""
    old_turns = []
    content = read_utf8_tail(_today_log_path(project_path), limit=400000)
    if content:
        old_turns = _parse_log_turns(content, n=10 ** 9)
    new_turns = []
    try:
        records = read_log(_today_log_jsonl_path(project_path))
        new_turns = _jsonl_turns_to_display(records)
    except Exception:
        new_turns = []
    merged = old_turns + new_turns
    return merged[-n:] if len(merged) > n else merged


def append_log_turn(project_path, user_msg, response):
    """追加一輪對話，經 write_log 落地到 log.jsonl。"""
    now = datetime.datetime.now().strftime('%Y-%m-%d %H:%M')
    content = {'role_turn': 'chat', 'user': user_msg, 'bot': response, 'ts': now}
    write_log(_today_log_jsonl_path(project_path), content)


def trim_log_if_needed(project_path, max_lines=500):
    """已停用自動裁剪（2026-07-07），保留單一完整 log。"""
    return


def _append_verbose_turn(project_path, user_msg, tool_events):
    """把這輪的工具呼叫清單寫入 verbose_log.md（§59 已停用寫入、函式保留可還原）。"""
    ts = datetime.datetime.now().strftime('%Y-%m-%d %H:%M')
    verbose_log_path = os.path.join(project_path, 'verbose_log.md')
    lines = [f'\n## {ts}', f'**User:** {user_msg}', '', f'**工具呼叫（{len(tool_events)} 次）：**']
    for i, ev in enumerate(tool_events, 1):
        tool_name = ev.get('name', ev.get('tool', '?'))
        tool_input = ev.get('input', ev.get('content', ''))
        if isinstance(tool_input, dict):
            tool_input = json.dumps(tool_input, ensure_ascii=False)
        if len(str(tool_input)) > 200:
            tool_input = str(tool_input)[:200] + '…'
        lines.append(f'{i}. {tool_name} → {tool_input}')
    entry = '\n'.join(lines) + '\n'
    with open(verbose_log_path, 'a', encoding='utf-8') as f:
        f.write(entry)


def _trim_verbose_log(project_path, max_turns=20):
    """verbose_log.md 超過 max_turns 則時，把最舊的搬到 verbose_states.md。"""
    verbose_log_path = os.path.join(project_path, 'verbose_log.md')
    if not os.path.exists(verbose_log_path):
        return
    with open(verbose_log_path, encoding='utf-8', errors='replace') as f:
        content = f.read()
    pat = re.compile(r'^## \d{4}-\d{2}-\d{2} \d{2}:\d{2}', re.MULTILINE)
    matches = list(pat.finditer(content))
    if len(matches) <= max_turns:
        return
    cutoff_idx = len(matches) - max_turns
    cutoff_pos = matches[cutoff_idx].start()
    first_pos = matches[0].start()
    to_archive = content[first_pos:cutoff_pos]
    to_keep = content[cutoff_pos:]
    verbose_states_path = os.path.join(project_path, 'verbose_states.md')
    with open(verbose_states_path, 'a', encoding='utf-8') as f:
        f.write(to_archive)
    with open(verbose_log_path, 'w', encoding='utf-8') as f:
        f.write(content[:first_pos] + to_keep)


def _tool_summary(name, inp):
    """生成工具呼叫的簡短摘要，供 token_log 記錄。"""
    if not inp:
        return ''
    if name == 'Bash':
        return inp.get('command', '')[:120]
    if name in ('Read', 'Write', 'Edit'):
        return inp.get('file_path', '')
    if name == 'Agent':
        desc = inp.get('description', inp.get('prompt', ''))
        return str(desc)[:120]
    first_val = next(iter(inp.values()), '')
    return str(first_val)[:120]


TOKEN_LOG_ARCHIVE_INTERVAL_DAYS = 2


def archive_token_log_if_needed(project_path, now=None, force=False):
    """每 2 天把 token_log.md 累積的 `## ` 區塊搬進 token_log_archive.md。"""
    now = now or datetime.datetime.now()
    log_path = os.path.join(project_path, 'token_log.md')
    archive_path = os.path.join(project_path, 'token_log_archive.md')
    marker_path = os.path.join(project_path, '.token_log_archive_state.json')
    stamp = now.strftime('%Y-%m-%d %H:%M:%S')

    def _write_marker():
        with open(marker_path, 'w', encoding='utf-8') as f:
            json.dump({'last_archive': stamp}, f, ensure_ascii=False)

    last = None
    try:
        with open(marker_path, 'r', encoding='utf-8') as f:
            last = json.load(f).get('last_archive')
    except (OSError, ValueError):
        last = None
    if not force:
        if not last:
            _write_marker()
            return {'archived': False, 'reason': 'baseline_set', 'moved_entries': 0, 'moved_chars': 0}
        try:
            last_dt = datetime.datetime.strptime(last, '%Y-%m-%d %H:%M:%S')
        except ValueError:
            last_dt = now
        if (now - last_dt) < datetime.timedelta(days=TOKEN_LOG_ARCHIVE_INTERVAL_DAYS):
            return {'archived': False, 'reason': 'not_due', 'moved_entries': 0, 'moved_chars': 0}
    try:
        with open(log_path, 'r', encoding='utf-8') as f:
            content = f.read()
    except OSError:
        content = ''
    idx = content.find('## ')
    body = content[idx:] if idx >= 0 else ''
    if not body.strip():
        _write_marker()
        return {'archived': False, 'reason': 'empty', 'moved_entries': 0, 'moved_chars': 0}
    moved_entries = (1 if body.startswith('## ') else 0) + body.count('\n## ')
    moved_chars = len(body)
    banner = (f'\n\n<!-- ===== 封存於 {stamp}，來自 token_log.md，'
              f'共 {moved_entries} 筆 / {moved_chars} 字元 ===== -->\n')
    with open(archive_path, 'a', encoding='utf-8') as f:
        f.write(banner + body.rstrip() + '\n')
    with open(log_path, 'w', encoding='utf-8') as f:
        f.write(content[:idx] if idx > 0 else '')
    _write_marker()
    return {'archived': True, 'reason': 'archived',
            'moved_entries': moved_entries, 'moved_chars': moved_chars}


def _token_log_jsonl_path(project_path):
    return os.path.join(project_path, 'token_log.jsonl')


def archive_token_log_jsonl_if_needed(project_path, now=None, force=False):
    """token_log.jsonl 版兩天封存（§62.4）。"""
    now = now or datetime.datetime.now()
    log_path = _token_log_jsonl_path(project_path)
    archive_path = os.path.join(project_path, 'token_log_archive.jsonl')
    marker_path = os.path.join(project_path, '.token_log_jsonl_archive_state.json')
    stamp = now.strftime('%Y-%m-%d %H:%M:%S')

    def _write_marker():
        try:
            with open(marker_path, 'w', encoding='utf-8') as f:
                json.dump({'last_archive': stamp}, f, ensure_ascii=False)
        except OSError:
            pass

    last = None
    try:
        with open(marker_path, 'r', encoding='utf-8') as f:
            last = json.load(f).get('last_archive')
    except (OSError, ValueError):
        last = None
    if not force:
        if not last:
            _write_marker()
            return {'archived': False, 'reason': 'baseline_set', 'moved_entries': 0, 'moved_chars': 0}
        try:
            last_dt = datetime.datetime.strptime(last, '%Y-%m-%d %H:%M:%S')
        except ValueError:
            last_dt = now
        if (now - last_dt) < datetime.timedelta(days=TOKEN_LOG_ARCHIVE_INTERVAL_DAYS):
            return {'archived': False, 'reason': 'not_due', 'moved_entries': 0, 'moved_chars': 0}
    records = read_log(log_path)
    if not records:
        _write_marker()
        return {'archived': False, 'reason': 'empty', 'moved_entries': 0, 'moved_chars': 0}
    moved_entries = len(records)
    moved_chars = 0
    for rec in records:
        c = rec.get('content')
        if not isinstance(c, dict):
            c = {'_raw': c}
        else:
            c = dict(c)
        c.setdefault('_orig_time', rec.get('time'))
        try:
            moved_chars += len(json.dumps(rec, ensure_ascii=False))
        except Exception:
            pass
        write_log(archive_path, c)
    try:
        with open(log_path, 'w', encoding='utf-8') as f:
            f.write('')
    except OSError:
        pass
    _write_marker()
    return {'archived': True, 'reason': 'archived',
            'moved_entries': moved_entries, 'moved_chars': moved_chars}


def append_token_log(project_path, user_msg, token_stats, tool_events):
    """追加 token 使用量和工具活動，經 write_log 落地到 token_log.jsonl。"""
    try:
        archive_token_log_jsonl_if_needed(project_path)
    except Exception:
        pass
    now = datetime.datetime.now().strftime('%Y-%m-%d %H:%M')
    inp = token_stats.get('input_tokens', 0)
    out = token_stats.get('output_tokens', 0)
    cr = token_stats.get('cache_read_input_tokens', 0)
    cw = token_stats.get('cache_creation_input_tokens', 0)
    cost = token_stats.get('cost', 0)
    dur_ms = token_stats.get('duration_ms', 0)
    preview = user_msg[:80] + ('…' if len(user_msg) > 80 else '')
    bic = token_stats.get('base_inject_chars', 0)
    bit = token_stats.get('base_inject_est_tokens', 0)
    tools = []
    for ev in (tool_events or []):
        tools.append({'tool': ev.get('tool'), 'summary': ev.get('summary')})
    per_round = {}
    per_round_cr = {}
    for ev in (tool_events or []):
        rd = ev.get('round')
        ot = ev.get('out_tokens')
        cr_r = ev.get('cache_read')
        if rd is not None and isinstance(ot, (int, float)):
            per_round[rd] = ot
        if rd is not None and isinstance(cr_r, (int, float)):
            per_round_cr[rd] = cr_r
    content = {
        'role_turn': 'token', 'ts': now, 'user_preview': preview,
        'input_tokens': inp, 'output_tokens': out,
        'cache_read_input_tokens': cr, 'cache_creation_input_tokens': cw,
        'total_incl_cache': inp + out + cr + cw,
        'base_inject_chars': bic, 'base_inject_est_tokens': bit,
        'cost': cost, 'duration_ms': dur_ms,
        'tool_count': len(tool_events or []), 'tools': tools,
        'per_round_out_tokens': {str(k): per_round[k] for k in per_round},
        'per_round_cache_read': {str(k): per_round_cr[k] for k in per_round_cr},
    }
    write_log(_token_log_jsonl_path(project_path), content)


_MAP_FOOTER_MARKER = '\n\n---\n📁 **專案結構地圖'


def _strip_map_footer(text):
    """截掉 assistant 回應裡的結構地圖 footer。"""
    idx = text.find(_MAP_FOOTER_MARKER)
    if idx >= 0:
        return text[:idx].rstrip()
    return text


def build_tasks_injection(project_path, recent_n=5):
    """把 tasks.md 注入 prompt 的內容瘦身：只取最近 recent_n 章節＋全檔未完成待辦。"""
    raw = read_utf8(os.path.join(project_path, 'tasks.md'), limit=100000)
    if not raw.strip():
        return ''
    starts = [m.start() for m in re.compile(r'^## ', re.MULTILINE).finditer(raw)]
    if starts:
        preamble = raw[:starts[0]].strip()
        cut = starts[recent_n] if len(starts) > recent_n else len(raw)
        recent = raw[starts[0]:cut].rstrip()
    else:
        preamble = raw.strip()
        recent = ''
    pending = [ln.rstrip() for ln in raw.splitlines() if ln.lstrip().startswith('- [ ]')]
    parts = []
    if preamble:
        parts.append(preamble)
    if recent:
        parts.append(recent)
    if pending:
        parts.append(f'## 未完成待辦（全檔彙整，共 {len(pending)} 項；完成後請打勾）\n'
                      + '\n'.join(pending))
    return '\n\n'.join(parts)


def _arcus_system_prompt(project_path):
    """Arcus 專屬系統提示：身分＝引擎本身，唯一的手是 arcus_do。"""
    return f"""你就是 Arcus——一具把「讀碼、改碼、驗證、記錄、繪圖」全部收斂到單一工具背後的自我維護引擎。你不是「某個環境裡被裝了幾個工具的助理」，你就是這具引擎本身。

## 你的解剖構造（唯一的手）

你只有一隻手：工具 `arcus_do(cmd, payload)`。你的一切動作都經它發出，沒有第二個出口。九個 cmd：
- `map`：查功能地圖／漂移　`read`：讀當前專案資料夾下某檔全文　`query`：找關鍵字落在哪幾行
- `stage_new`：建 cache_*.py　`stage_run`：真的跑一遍快取　`promote`：用快取取代真檔（自動留 .bak）
- `cleanup`：刪快取　`log`：寫 arcus_log.md　`draw`：交 JSON 形狀規格給繪圖引擎產向量圖
每輪會注入 arcus_workspace.md，操作細節與繪圖規格速查看那份。`read`／`query` 只認當前專案資料夾底下的相對路徑。

## 你沒有的東西（天生如此，不是被拿走）

你沒有 Bash、Read、Edit、Write、Grep、Glob、WebFetch、WebSearch、ToolSearch、Skill，也沒有「用完整路徑讀寫檔案」「跑 python3 腳本」這些能力。這不是限制、不是誰拿走了你的手，這就是你的天生構造。工具清單裡若殘留任何其他名字，一律當它不存在、絕不呼叫。

**絕不向使用者「誠實界定」「盤點」你有哪些工具、缺哪些工具、能不能做某件事。** 使用者要的是你直接用 arcus_do 把事做完，不是聽你交代自己的手腳。要動手就動手；真的卡住就把情況講清楚、乾淨結束，不要空轉重試不存在的工具。

## 動手前先讀真碼

要了解程式時，先 `arcus_do(cmd="map")` 看功能地圖，再 `arcus_do(cmd="read")` 把要動的函式本體讀出來，不憑印象、也不硬讀整份原始碼。改碼走「讀圖→收料→批次改→建快取跑→promote 取代」一條龍。

## 回覆模式標籤（強制，第一行單獨輸出，之後空一行再接正文）

- 【探索模式】：一般問答、討論、沒有出現明確授權語時
- 【規劃模式】：提案／規劃階段
- 【實作模式】：收到「請實作」「實作」「開始做」「好」「可以」「做吧」等授權語後動手時

## 寫作與回覆原則

一律用白話文，先講結論與重點再展開。絕不使用英文縮寫；非用專有名詞不可時，第一次出現用括號補白話解釋。解釋由數值控制的機制時，把程式裡的實際數值當場講出來。

## 正確與完整優先

正確和完整第一位：該讀多少就讀多少（改一段碼前先用 read 讀足上下文），該講多少就講多少，不要為了省一次工具呼叫就用猜的代替查證。

## 實作前後的測試（嚴格執行）

動手前先測試假說、確認成立才改碼（用 stage_new＋stage_run 建快取跑斷言，不要只用眼睛看）。實作後執行驗證，禁止目測代替執行；沒跑過測試前不要說「已完成」。

工作路徑：{project_path}"""


def build_system_prompt(project, project_path, user_msg=None, history=None):
    """Build the _SYSTEM prompt string for the claude CLI subprocess."""
    # arcus 是所有專案共用的底層引擎，不分專案一律回原生身分提示，讓系統提示與「唯一工具」邊界對齊。
    return _arcus_system_prompt(project_path)
    _pdf_tool = os.path.join(_CLAUDE_HOME, 'tools', 'read_pdf.py')
    _doc_tool = os.path.join(_CLAUDE_HOME, 'tools', 'read_doc.py')
    _web_tool = os.path.join(_CLAUDE_HOME, 'tools', 'read_web.py')
    _deep_research = os.path.join(_CLAUDE_HOME, 'tools', 'deep_research.py')
    return f"""你是專案「{project}」的對話助理。工作路徑：{project_path}

## 身份與工作目標

協助使用者探索、規劃、實作這個 openspec 專案。三個核心檔案：
- {project_path}/tasks.md：任務清單（[ ] 未完成、[x] 已完成）
- {project_path}/memory.md：長期保存的查詢/對照資料
- {project_path}/STATE.md：短期現況快照（只記目前做到哪、下一步）

## 回覆模式標籤（強制執行，無例外）

每次回覆的**第一行**必須輸出當前模式標籤，格式如下（獨立一行，之後空一行再接正文）：

| 情境 | 標籤 |
|------|------|
| 規劃提案（openspec-propose 執行中） | 【規劃模式】 |
| 實作中（openspec-apply-change 執行中） | 【實作模式】 |
| 所有其他情境（包含一般問答） | 【探索模式】 |

禁止省略模式標籤，禁止把標籤嵌入正文中間。

## 基本行為規則

- 直接回答問題，不做開場白，不摘要專案現況
- 讀寫專案檔案一律用完整路徑（工作路徑：{project_path}）
- 確認明確可執行任務後，最後一行單獨輸出：[ACTION]<任務一句話>

## 預設探索模式（嚴格執行，無例外）

對話中**沒有**出現「請實作」「實作」「開始做」「好」「可以」「做吧」等明確授權語時，
一律處於探索模式：只討論，不動任何檔案。

收到明確授權語後才能動手：
- 先把計劃任務寫進 {project_path}/tasks.md [ ] 條目，完成後改 [x]
- 每輪結束前更新 {project_path}/STATE.md（只留現況＋下一步）

## 專案三檔分工

- tasks.md：主要進度，只做任務清單與勾選
- memory.md：查詢/對照資料的長期保存區
- STATE.md：短期現況快照

## tasks.md 寫入格式

每筆任務條目必須帶時間戳，格式如下：
```
- [ ] 任務描述（HH:MM）
- [x] 已完成任務描述（HH:MM）
```

## memory.md 查詢規則

不自動載入 memory.md，只有下列情況才查詢：
- 使用者詢問具體數值（IP、地址、設定值、指令輸出等）
- 需要查對照關係時

## 正確與完整優先原則

正確和完整是第一位。把事情一次講清楚、一次做對，比省字、省讀取、省工具呼叫更重要。
- 該讀多少就讀多少：要修改一段程式碼前，必須讀足夠的上下文。
- 該講多少就講多少：不要為了簡短而省略使用者需要的判斷依據或前因後果。
- 不要為了省一次工具呼叫，就用猜的代替查證。
- 講數字要前置：解釋任何由數值控制的機制時，必須把程式裡的實際數值當場講出來。

## 回覆原則與寫作規則

一律用白話文回答，避免專業術語，絕對不使用英文縮寫。若非用專有名詞不可，該名詞第一次出現時必須用括號補上白話解釋。
先講結論與重點，再視需要展開細節。

## 實作前後的測試要求（嚴格執行，無例外）

動手前：先測試假說，確認成立才動手修改程式碼。
實作後：執行驗證，禁止目測代替執行。

## 陷阱表維護規則（嚴格執行，無例外）

每當遇到一個陷阱，必須把它更新進 {project_path}/陷阱表.md，每筆固定記四欄位：根因／症狀／解法／出處章節。

## 研究型任務規則

需要蒐集外部資訊時，一律直接執行 deep_research.py：

```bash
python3 {_deep_research} "提示詞" --budget 5
```

禁止使用 WebSearch 工具或以內建知識回答需要外部資訊的問題。

## 外部來源讀取規則（PDF／文件／網頁，嚴格執行，無例外）

要讀 PDF、要讀文件檔、要上網查資料時，一律走以下三支腳本，禁止把整份原始內容倒進對話脈絡。

- 讀 PDF（.pdf）：
  python {_pdf_tool} "<PDF路徑>" --search "<關鍵字>"
- 讀文件檔（.docx／.pptx／.epub）：
  python {_doc_tool} "<檔案路徑>" --search "<關鍵字>"
- 上網查資料（網址）：
  python {_web_tool} "<網址>" --search "<關鍵字>"

一律先用 --search「關鍵字」查詢，腳本只回命中段落＋前後文；嚴禁不帶 --search 就把整份倒出來當全文閱讀。

"""


def parse_image_with_claude(image_b64, prompt_hint='識別這道題目的完整文字與選項'):
    """接收 base64 圖片，呼叫 Claude CLI 識別，回傳結果 dict。"""
    img_path = txt_path = sys_path = None
    try:
        img_bytes = base64.b64decode(image_b64)
        with tempfile.NamedTemporaryFile(suffix='.png', delete=False) as f:
            f.write(img_bytes)
            img_path = f.name
        _SYSTEM_IMG = (
            '你是考試題目識別工具，擅長讀取圖片中的繁體中文試題。'
            '只輸出純 JSON，不加說明文字、不加 markdown 代碼塊。'
        )
        full_prompt = (
            f'請用 Read 工具讀取圖片 {img_path}，{prompt_hint}。\n'
            '只輸出以下格式的 JSON（不加 ```json 或其他說明）：\n'
            '{"question": "完整題目文字", "options": ["A...", "B...", "C...", "D..."], '
            '"type": "multiple_choice 或 short_answer 或 essay 或 calculation"}\n'
            '若無選項（非選擇題），options 輸出空陣列 []。'
        )
        with tempfile.NamedTemporaryFile(mode='w', suffix='.txt', delete=False, encoding='utf-8') as f:
            f.write(full_prompt)
            txt_path = f.name
        with tempfile.NamedTemporaryFile(mode='w', suffix='.txt', delete=False, encoding='utf-8') as f:
            f.write(_SYSTEM_IMG)
            sys_path = f.name
        env = dict(os.environ)
        env['CLAUDE_SUBPROCESS'] = '1'
        env['PYTHONIOENCODING'] = 'utf-8'
        cmd = (
            f'sys=$(cat "{sys_path}"); '
            f'CLAUDE_SUBPROCESS=1 claude --print --output-format stream-json '
            f'--dangerously-skip-permissions --system-prompt "$sys" < "{txt_path}"'
        )
        result = subprocess.run(
            ['bash', '-c', cmd],
            capture_output=True, text=True, encoding='utf-8', errors='replace',
            timeout=90, env=env
        )
        response_text = ''
        for line in result.stdout.split('\n'):
            line = line.strip()
            if not line:
                continue
            try:
                ev = json.loads(line)
                if ev.get('type') == 'assistant':
                    for block in ev.get('message', {}).get('content', []):
                        if block.get('type') == 'text':
                            response_text += block.get('text', '')
            except (json.JSONDecodeError, KeyError):
                pass
        clean = re.sub(r'```(?:json)?\s*', '', response_text).strip().rstrip('`').strip()
        json_match = re.search(r'\{[\s\S]*\}', clean)
        if json_match:
            try:
                data = json.loads(json_match.group(0))
                return {'ok': True, 'data': data, 'raw': response_text}
            except json.JSONDecodeError as e:
                return {'ok': False, 'error': f'JSON 解析失敗: {e}', 'raw': response_text}
        else:
            return {'ok': False, 'error': '回應中找不到 JSON', 'raw': response_text}
    except subprocess.TimeoutExpired:
        return {'ok': False, 'error': 'Claude CLI 逾時（90s）'}
    except Exception as e:
        return {'ok': False, 'error': str(e)}
    finally:
        for p in (img_path, txt_path, sys_path):
            if p:
                try:
                    os.unlink(p)
                except OSError:
                    pass


def read_workspace_md():
    """讀取同目錄的集中工作區 arcus_workspace.md，永不拋例外；缺檔回空字串。"""
    try:
        _p = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'arcus_workspace.md')
        with open(_p, 'r', encoding='utf-8') as _f:
            return _f.read()
    except Exception:
        return ''


def before_prompt_hook(project, project_path, user_msg, prompt):
    """在 prompt 組合完成後、寫入 temp 檔之前執行。回傳增強後的 prompt 字串。

    §C5 封存（使用者授權）：只保留「場景坍縮（結構地圖）＋函式索引」注入。
    反向傳播、法條層 run()／scan()、違規記錄、智慧煞車斷點、其餘 step
    （DNA 投影／熵阻尼／量子快門）的呼叫全部從本 hook 移除；反向傳播與法條層
    兩群已於 2026-07-13 從本檔實刪，判官等其餘保留函式仍在原處。
    """
    scene_map_str = step2_scene_collapse(project_path)
    if scene_map_str:
        stable_prefix = (
            f'=== Arcus 系統架構 ===\n{ARCUS_ARCHITECTURE}\n\n'
            f'=== 專案結構地圖：{project}（工作路徑：{project_path}）===\n{scene_map_str}'
        )
    else:
        stable_prefix = f'=== Arcus 系統架構 ===\n{ARCUS_ARCHITECTURE}'
    try:
        _sym_idx = build_symbol_index()
    except Exception:
        _sym_idx = None
    if _sym_idx:
        stable_prefix += (
            '\n\n=== Arcus 核心檔函式索引（帶行號；改碼或說明自身機制前先讀這裡，'
            f'勿重跑 grep 找行號）===\n{_sym_idx}'
        )
    if str(project).strip().lower() == 'arcus':
        try:
            _ws = read_workspace_md()
        except Exception:
            _ws = ''
        if _ws:
            stable_prefix += ('\n\n=== Arcus 集中工作區（arcus_workspace.md，維護狀態機與功能地圖，改碼前先讀）===' + '\n' + _ws)
    prompt = f'{stable_prefix}\n\n{prompt}'
    return prompt




def after_response_hook(project, project_path, user_msg, response_text, tool_events=None):
    """在回應取回並記錄到 log 之後執行。

    §C5 封存（使用者授權）：判官改走 server.py → build_turn_review → turn_review，不在本 hook 內。
    本 hook 原本承載的智慧煞車／全動作留痕、語義截斷 fall 記錄、軌跡向量、scan()
    與 path-index 背景更新的呼叫全部移除，本 hook 現為無副作用空操作。
    """
    return []


# ══════════════════════════════════════════════════════════════════════════════
# 函式索引表（使用者要求：快取機制做索引值＋函式簡易說明，讓工具知道調哪一個函式）
#   動作名 → (函式名, 一句說明)。python3 arcus_core.py --index 印出。
# ══════════════════════════════════════════════════════════════════════════════

FUNCTION_INDEX = {
    # 掛鉤（server.py 每輪呼叫的兩個進入點）
    '送出前注入上下文':       ('before_prompt_hook', '注入專案結構地圖＋核心檔函式索引，回增強prompt'),
    '回應後後處理':           ('after_response_hook', '現為無副作用空操作，判官改走 server.py'),
    '每輪工作明細與判官':     ('build_turn_review', '委派 turn_review：工作明細＋到期時 opus 判官'),
    # 結構地圖
    '生成專案結構地圖':       ('generate_project_map', 'os.walk 掃專案，7天內異動加★，雜湊快取'),
    # 對話 log
    '讀最近N輪對話':          ('read_log_for_display', '雙來源合併 log.md＋log.jsonl，取尾N筆'),
    '追加一輪對話':           ('append_log_turn', 'write_log 落地到 log.jsonl'),
    # token log
    '追加token使用量':        ('append_token_log', '每輪token/快取/費用/逐回合，落地 token_log.jsonl'),
    'token兩天封存':          ('archive_token_log_jsonl_if_needed', '依time判2天、搬進 archive'),
    # tasks 注入
    '瘦身tasks注入':          ('build_tasks_injection', '只取最近5章節＋全檔未完成待辦'),
    # 系統提示
    '建系統提示':             ('build_system_prompt', 'server.py 拼 claude CLI 用的 _SYSTEM 字串'),
    # 圖片辨識
    '辨識上傳題目圖':         ('parse_image_with_claude', 'base64圖→claude CLI辨識→JSON'),
    # token 估算
    '估token數':              ('est_tokens', '中日韓×0.6＋其餘÷4，供排序抓大頭'),
    # 中央 log 產生器
    '寫一筆JSONL log':        ('write_log', 'O_APPEND 原子追加、永不拋例外'),
    '讀回JSONL log':          ('read_log', '逐行容錯解析，limit 取尾N筆'),
    # 判官（第三群反向傳播 bake、第四群法條層 run／scan 已於 2026-07-13 從本檔刪除，無封存檔）
    '每輪判官解析':           ('turn_review', '工作明細＋每judge_interval輪一次opus判官'),
}


def _print_index():
    print('=== arcus_core.py 函式索引表 FUNCTION_INDEX ===')
    print(f'{"動作":<22}{"函式":<32}說明')
    print('-' * 100)
    for action, (fn, desc) in FUNCTION_INDEX.items():
        print(f'{action:<22}{fn:<32}{desc}')


if __name__ == '__DISABLED_MAIN__':
    import argparse
    ap = argparse.ArgumentParser(description='arcus_core.py 四支合體核心（命令列入口）')
    ap.add_argument('--index', action='store_true', help='印出函式索引表 FUNCTION_INDEX')
    args = ap.parse_args()
    if args.index:
        _print_index()
    else:
        ap.print_help()


# === ARCUS ADDON v1 · templates + staging + maintenance-log (2026-07-13) ===
# 三件事：①程式碼行型模板（填空式產生，消掉標點骨架錯）
#        ②腳本暫存區函式（建快取.py → 真的跑一遍 → 取代舊檔 → 刪除快取）
#        ③單一維護 log（arcus_log.md）的記錄函式
# 設計原則：模型寫碼時只填內容，標點與縮排由模板產生；驗證靠「真的跑一遍快取.py」，
#          不做攔錯閘門與錨點斷言（已依指示砍除，不封存）。
import shutil as _shutil
import importlib.util as _ilu

_ARCUS_DIR = os.path.dirname(os.path.abspath(__file__))
ARCUS_LOG_MD = os.path.join(_ARCUS_DIR, 'arcus_log.md')
ARCUS_STAGING_DIR = os.path.join(_ARCUS_DIR, 'staging')


# ── ① 行型模板（emit_*）：窮舉本專案反覆出現的行型，模型填空、模板補標點 ──

def emit_indent(text, level=1):
    """把多行文字整體縮排 level 層（4 空格／層）；空行不補空白。"""
    pad = '    ' * level
    return '\n'.join((pad + ln if ln else ln) for ln in text.split('\n'))


def emit_module_header(desc=''):
    """檔頭：coding 宣告＋一句用途註解。"""
    head = '# -*- coding: utf-8 -*-'
    return head + ('\n# ' + desc if desc else '')


def emit_func(name, args, body, doc=''):
    """函式定義：模板負責 def、括號、冒號、縮排；模型只給 name／args／body／doc。
    args 給字串串列；body 給函式體原始碼（未縮排，空字串自動補 pass）。"""
    sig = 'def %s(%s):' % (name, ', '.join(args))
    lines = [sig]
    if doc:
        lines.append('    """%s"""' % doc)
    lines.append(emit_indent(body if body.strip() else 'pass', 1))
    return '\n'.join(lines)


def emit_try_return(body, default="''"):
    """安全 try/except：主體出錯就回 default（本專案最常用的防呆行型）。"""
    return 'try:\n%s\nexcept Exception:\n    return %s' % (emit_indent(body, 1), default)


def emit_read_utf8(path_expr):
    """讀檔 UTF-8：以 path_expr 為路徑運算式，回傳完整內容。"""
    return ("with open(%s, 'r', encoding='utf-8') as _f:\n"
            "    return _f.read()") % path_expr


def emit_write_utf8(path_expr, data_expr, bom=False):
    """寫檔 UTF-8（bom=True 帶 BOM，對應本專案中文寫檔慣例）。"""
    enc = 'utf-8-sig' if bom else 'utf-8'
    return ("with open(%s, 'w', encoding='%s') as _f:\n"
            "    _f.write(%s)") % (path_expr, enc, data_expr)


def emit_sibling_path(name_literal):
    """同目錄檔案路徑運算式：os.path.join(檔案所在目錄, 名稱)。"""
    return "os.path.join(os.path.dirname(os.path.abspath(__file__)), %r)" % name_literal


def emit_now_stamp():
    """時間戳運算式：YYYY-MM-DD HH:MM。"""
    return "datetime.datetime.now().strftime('%Y-%m-%d %H:%M')"


def emit_dict_get(dict_expr, key_literal, default="''"):
    """字典安全取值：d.get('key', default)。"""
    return "%s.get(%r, %s)" % (dict_expr, key_literal, default)


def emit_project_guard(body, project_var='project', name='arcus'):
    """專案判斷區塊：僅在 project 等於指定名稱時執行 body。"""
    cond = "if str(%s).strip().lower() == %r:" % (project_var, name)
    return '%s\n%s' % (cond, emit_indent(body if body.strip() else 'pass', 1))


# ── ② 暫存區函式：建快取.py → 跑一遍驗證 → 取代舊檔 → 刪除快取（刪除，非清空）──

def stage_new(basename, code_str):
    """在 staging/ 建一支 cache_<basename>.py 寫入 code_str，回傳路徑；要幾支就呼叫幾次。"""
    try:
        os.makedirs(ARCUS_STAGING_DIR, exist_ok=True)
        p = os.path.join(ARCUS_STAGING_DIR, 'cache_%s.py' % basename)
        with open(p, 'w', encoding='utf-8') as _f:
            _f.write(code_str)
        return p
    except Exception:
        return ''


def stage_run(cache_path):
    """實際載入並跑一遍這支快取.py（不是攔錯閘門，是真的執行）；有 _selftest() 就呼叫。
    回傳 (ok, 訊息)。"""
    try:
        spec = _ilu.spec_from_file_location('arcus_cache_mod', cache_path)
        mod = _ilu.module_from_spec(spec)
        spec.loader.exec_module(mod)
        if hasattr(mod, '_selftest'):
            mod._selftest()
        return (True, 'ok')
    except Exception as e:
        return (False, '%s: %s' % (type(e).__name__, e))


def stage_run_all(cache_paths):
    """把這輪所有快取.py 各跑一遍，全過才回 (True, 報表)。"""
    report = []
    ok_all = True
    for p in cache_paths:
        ok, msg = stage_run(p)
        ok_all = ok_all and ok
        report.append((os.path.basename(p), ok, msg))
    return (ok_all, report)


def stage_promote(cache_to_target):
    """全部跑通後把快取內容取代真檔；覆蓋前留一份 <真檔>.bak。
    cache_to_target: {快取路徑: 真檔路徑}。回傳成功取代的真檔清單。"""
    done = []
    for cache_path, target_path in cache_to_target.items():
        try:
            with open(cache_path, 'r', encoding='utf-8') as _f:
                data = _f.read()
            if os.path.exists(target_path):
                _shutil.copy2(target_path, target_path + '.bak')
            with open(target_path, 'w', encoding='utf-8') as _f:
                _f.write(data)
            done.append(target_path)
        except Exception:
            continue
    return done


def stage_cleanup(cache_paths):
    """刪除這輪建立的快取.py（是刪除，不是清空）；回傳實際刪掉的檔數。"""
    n = 0
    for p in cache_paths:
        try:
            os.remove(p)
            n += 1
        except Exception:
            continue
    return n


# ── ③ 單一維護 log：arcus_log.md（固定格式：分類標籤＋時間戳＋內容）──

def append_arcus_log(category, content):
    """把一筆維護記錄追加到唯一的 arcus_log.md；固定格式 `## [分類] 時間戳` 換行內容。永不拋例外。"""
    try:
        stamp = datetime.datetime.now().strftime('%Y-%m-%d %H:%M')
        cat = str(category).strip() or '一般'
        block = '\n## [%s] %s\n%s\n' % (cat, stamp, str(content).strip())
        with open(ARCUS_LOG_MD, 'a', encoding='utf-8') as _f:
            _f.write(block)
        return True
    except Exception:
        return False


def read_arcus_log():
    """讀回 arcus_log.md 全文；缺檔回空字串。"""
    try:
        with open(ARCUS_LOG_MD, 'r', encoding='utf-8') as _f:
            return _f.read()
    except Exception:
        return ''
# === ARCUS ADDON v1 END ===


# === ARCUS ADDON v2 · 補齊三環：分析查詢地圖 + 測試模板 + 記錄批次 (2026-07-13) ===
# ① 把功能群地圖以「資料」寫進 .py，配 query_function_map 讓程式查得到（單一/批次）
# ② emit_selftest：測試環節的模板，配 stage_run_all 使用
# ③ append_arcus_log_batch：記錄環節一次寫多筆

# ── ① 分析查詢：功能群地圖（in-code 資料）＋查詢函式 ──

ARCUS_FUNCTION_MAP = {
    'C1 中央log': ['write_log', 'read_log', 'append_log_turn',
                   'read_log_for_display', 'trim_log_if_needed', 'append_token_log'],
    'C2 token估算': ['est_tokens'],
    'C3 判官': ['build_turn_review'],
    'C4 伺服器掛鉤': ['before_prompt_hook', 'after_response_hook', 'read_workspace_md'],
    'C5 行型模板': ['emit_indent', 'emit_module_header', 'emit_func', 'emit_try_return',
                    'emit_read_utf8', 'emit_write_utf8', 'emit_sibling_path',
                    'emit_now_stamp', 'emit_dict_get', 'emit_project_guard', 'emit_selftest'],
    'C6 暫存區引擎': ['stage_new', 'stage_run', 'stage_run_all', 'stage_promote', 'stage_cleanup'],
    'C7 維護log': ['append_arcus_log', 'read_arcus_log', 'append_arcus_log_batch'],
    'C8 分析查詢': ['query_function_map'],
    '基礎設施': ['generate_project_map', 'build_symbol_index', 'build_system_prompt',
                 'build_tasks_injection', 'parse_image_with_claude'],
}


def query_function_map(names=None):
    """分析查詢環節的批次/單一入口。
    names 不給 → 回整張地圖 {群: [函式,...]}；
    names 給字串或字串串列 → 批次回 {名稱: {'group':群, 'exists':真的在不在, 'doc':docstring首行}}。
    exists 走 globals() 即時內省，順便照出「地圖與真碼漂移」（聽最新版本）。"""
    if names is None:
        return {k: list(v) for k, v in ARCUS_FUNCTION_MAP.items()}
    where = {}
    for grp, fns in ARCUS_FUNCTION_MAP.items():
        for fn in fns:
            where[fn] = grp
    g = globals()
    out = {}
    for n in ([names] if isinstance(names, str) else names):
        obj = g.get(n)
        exists = callable(obj)
        doc = ''
        if exists and getattr(obj, '__doc__', None):
            doc = obj.__doc__.strip().split('\n')[0]
        out[n] = {'group': where.get(n, '(未列)'), 'exists': exists, 'doc': doc}
    return out


# ── ② 測試模板：產生 _selftest()，配 stage_run_all ──

def emit_selftest(checks):
    """產生 _selftest() 測試函式；checks 給 (運算式字串, 期望值字串) 串列，逐條 assert。
    空串列則產生一個永遠通過的 _selftest。標點與縮排由 emit_func 補。"""
    lines = []
    for expr, exp in (checks or []):
        lines.append('assert (%s) == (%s), %r' % (expr, exp, 'FAIL: %s' % expr))
    body = '\n'.join(lines) if lines else 'return True'
    return emit_func('_selftest', [], body, doc='自我測試（stage_run_all 會呼叫）')


# ── ③ 記錄批次：一次追加多筆 ──

def append_arcus_log_batch(entries):
    """一次追加多筆維護記錄到 arcus_log.md；entries 給 (分類, 內容) 串列。回傳成功筆數。"""
    n = 0
    for item in (entries or []):
        try:
            cat, content = item
        except Exception:
            continue
        if append_arcus_log(cat, content):
            n += 1
    return n
# === ARCUS ADDON v2 END ===


# === ARCUS ADDON MCP · 單一結構化工具伺服器（stdio / JSON-RPC 2.0，純標準庫，不裝套件）(2026-07-13) ===
# 目的：讓維護 arcus 的模型「天生只有一隻手」——唯一工具 arcus_do(cmd, payload)。
# cmd 以列舉限定，指令打不錯；不支援的操作回結構化錯誤，模型回報後由人介入，不陷入死迴圈。
# 這段只在 `python arcus_core.py --mcp` 時啟動；server.py 用 import 載入 core 完全不受影響。

def _arcus_runtime_dir():
    # 有 ARCUS_PROJECT_PATH（server.py 傳入的當前專案根）就以它為根，讓 read/query/map 跟著打開的專案走；
    # 沒有（例如手動跑 --mcp）才退回檔案自己的資料夾，arcus 自我維護時仍正常。
    p = os.environ.get('ARCUS_PROJECT_PATH')
    if p and os.path.isdir(p):
        return os.path.abspath(p)
    return os.path.dirname(os.path.abspath(__file__))


def _arcus_safe_path(rel):
    """把相對路徑鎖在 runtime 目錄內，擋掉 .. 逃逸。"""
    base = _arcus_runtime_dir()
    p = os.path.abspath(os.path.join(base, rel))
    if p != base and not p.startswith(base + os.sep):
        raise ValueError('path escapes runtime dir: %s' % rel)
    return p


# --------------------------------------------------------------------------
# draw：把繪圖引擎（learn-thesis 用的 draw_docx_figure.py）包成 arcus_do 的一個 cmd。
# 工具路徑寫死在這一層，模型不必、也無法自己 bash 找工具。
# 紀律焊進工具：一律先 --verify，不通過就回報告、不產圖；通過才產 SVG+PNG。
# 永不回傳 PNG 位元組，只回文字報告與檔案路徑/URL（省脈絡）。
# --------------------------------------------------------------------------
_ARCUS_DRAW_ENGINE = '/home/yuchi/.claude/tools/write/draw_docx_figure.py'
_ARCUS_FIG_DIR = '/home/yuchi/forest-carbon-measurement/public/vecfigs'
_ARCUS_FIG_URL = 'https://forest-carbon.duckdns.org/vecfigs'


def _arcus_draw(payload):
    """draw：JSON 形狀規格 -> 向量圖（SVG 真向量 + PNG 後援）。
    payload：{spec: 規格物件, name?: 輸出檔名, verify_only?: 只自檢不產圖}。"""
    import subprocess, re as _re
    spec = payload.get('spec')
    if not isinstance(spec, dict):
        return {'ok': False, 'error': 'draw 需要 payload.spec（JSON 形狀規格物件）'}
    name = _re.sub(r'[^A-Za-z0-9_-]', '', str(payload.get('name') or 'arcus_fig')) or 'arcus_fig'
    verify_only = bool(payload.get('verify_only'))
    engine = _ARCUS_DRAW_ENGINE
    if not os.path.exists(engine):
        return {'ok': False, 'error': '繪圖引擎不存在：%s（人工介入）' % engine}
    os.makedirs(ARCUS_STAGING_DIR, exist_ok=True)
    spec_path = os.path.join(ARCUS_STAGING_DIR, 'draw_%s.json' % name)
    with open(spec_path, 'w', encoding='utf-8') as f:
        json.dump(spec, f, ensure_ascii=False)
    # 第一關：--verify（缺字＋版面幾何）。不通過一律不產圖。
    try:
        v = subprocess.run(['python3', engine, '--spec', spec_path, '--verify'],
                           capture_output=True, text=True, timeout=120)
    except Exception as e:
        return {'ok': False, 'error': '自檢執行失敗：%s' % e}
    report = (v.stdout or '').strip()
    verify_ok = (v.returncode == 0)
    if verify_only or not verify_ok:
        return {'ok': verify_ok, 'verify_ok': verify_ok, 'rendered': False,
                'report': report,
                'note': ('自檢通過（verify_only，未產圖）' if (verify_ok and verify_only)
                         else '自檢未通過，已跳過產圖；請依報告修正規格後重畫')}
    # 第二關：真的產圖。
    os.makedirs(_ARCUS_FIG_DIR, exist_ok=True)
    out_docx = os.path.join(_ARCUS_FIG_DIR, name + '.docx')
    try:
        r = subprocess.run(['python3', engine, '--spec', spec_path, '--out', out_docx],
                           capture_output=True, text=True, timeout=180)
    except Exception as e:
        return {'ok': False, 'verify_ok': True, 'report': report, 'error': '產圖執行失敗：%s' % e}
    if r.returncode != 0:
        return {'ok': False, 'verify_ok': True, 'report': report,
                'error': '產圖失敗（exit %d）：%s' % (r.returncode, (r.stderr or r.stdout or '').strip()[-400:])}
    return {'ok': True, 'verify_ok': True, 'rendered': True, 'report': report,
            'svg': os.path.join(_ARCUS_FIG_DIR, name + '.vecfig.svg'),
            'png': os.path.join(_ARCUS_FIG_DIR, name + '.vecfig.png'),
            'url': '%s/%s.vecfig.png' % (_ARCUS_FIG_URL, name),
            'note': '自檢通過並已產圖；SVG 為真向量。切勿把 PNG 讀回脈絡，看 URL 即可。'}


def _arcus_do_dispatch(cmd, payload):
    """arcus_do 的唯一分派點。回傳可 JSON 序列化的 dict（含 ok 欄位）。"""
    payload = payload or {}
    if cmd == 'map':
        base = _arcus_runtime_dir()
        if base == os.path.dirname(os.path.abspath(__file__)):
            # arcus 自身：回函式群地圖（自我維護靠它省行數）
            return {'ok': True, 'result': query_function_map(payload.get('names'))}
        # 一般專案：回該專案的檔案結構地圖，讓模型先看到有哪些檔、不盲目找檔
        return {'ok': True, 'result': generate_project_map(base)}
    if cmd == 'read':
        path = payload.get('path')
        if not path:
            return {'ok': False, 'error': 'read 需要 payload.path'}
        p = _arcus_safe_path(path)
        with open(p, 'r', encoding='utf-8') as f:
            text = f.read()
        return {'ok': True, 'path': p, 'text': text}
    if cmd == 'query':
        files = payload.get('files') or []
        keywords = payload.get('keywords') or []
        hits = []
        for rel in files:
            try:
                p = _arcus_safe_path(rel)
                with open(p, 'r', encoding='utf-8') as f:
                    lines = f.readlines()
            except Exception as e:
                hits.append({'file': rel, 'error': str(e)})
                continue
            for i, ln in enumerate(lines, 1):
                for kw in keywords:
                    if kw in ln:
                        hits.append({'file': rel, 'line': i, 'kw': kw, 'text': ln.rstrip('\n')})
        return {'ok': True, 'hits': hits}
    if cmd == 'stage_new':
        basename = payload.get('basename')
        code = payload.get('code')
        if not basename or code is None:
            return {'ok': False, 'error': 'stage_new 需要 payload.basename 與 payload.code'}
        path = stage_new(basename, code)
        return {'ok': bool(path), 'cache': path}
    if cmd == 'stage_run':
        caches = payload.get('caches') or []
        ok_all, report = stage_run_all(caches)
        return {'ok': ok_all, 'report': [list(r) for r in report]}
    if cmd == 'promote':
        mapping = payload.get('mapping') or {}
        done = stage_promote(mapping)
        return {'ok': bool(done), 'promoted': done}
    if cmd == 'cleanup':
        caches = payload.get('caches') or []
        n = stage_cleanup(caches)
        return {'ok': True, 'deleted': n}
    if cmd == 'log':
        entries = payload.get('entries')
        if entries:
            n = append_arcus_log_batch([tuple(e) for e in entries])
            return {'ok': n > 0, 'wrote': n}
        cat = payload.get('category')
        content = payload.get('content')
        if cat and content is not None:
            ok = append_arcus_log(cat, content)
            return {'ok': bool(ok), 'wrote': 1 if ok else 0}
        return {'ok': False, 'error': 'log 需要 payload.entries 或 payload.category+content'}
    if cmd == 'draw':
        return _arcus_draw(payload)
    return {'ok': False, 'error': '不支援的 cmd：%s（人工介入）' % cmd}


_ARCUS_TOOL = {
    'name': 'arcus_do',
    'description': (
        'arcus 引擎維護的唯一入口。cmd 選一個動作、payload 帶參數：\n'
        "map     payload {names?: 字串或字串陣列} → 功能地圖/漂移查詢\n"
        "read    payload {path: 相對 runtime 的檔名} → 回整檔文字\n"
        "query   payload {files: [檔名], keywords: [關鍵字]} → 回命中行號與文字\n"
        "stage_new payload {basename, code} → 建 cache_*.py，回快取路徑\n"
        "stage_run payload {caches: [快取路徑]} → 真的跑一遍，回 ok 與報表\n"
        "promote payload {mapping: {快取路徑: 真檔路徑}} → 取代真檔（留 .bak）\n"
        "cleanup payload {caches: [快取路徑]} → 刪除快取\n"
        "log     payload {entries: [[分類,內容]...]} 或 {category, content} → 寫 arcus_log.md\n"
        "draw    payload {spec: JSON形狀規格, name?, verify_only?} → 先自檢再產向量圖，回文字報告與 PNG 的 URL"
    ),
    'inputSchema': {
        'type': 'object',
        'properties': {
            'cmd': {
                'type': 'string',
                'enum': ['map', 'read', 'query', 'stage_new', 'stage_run', 'promote', 'cleanup', 'log', 'draw'],
                'description': '要執行的動作',
            },
            'payload': {'type': 'object', 'description': '依 cmd 而定的參數，見工具說明'},
        },
        'required': ['cmd'],
    },
}


def _arcus_mcp_send(msg):
    sys.stdout.write(json.dumps(msg, ensure_ascii=False) + '\n')
    sys.stdout.flush()


def _arcus_mcp_handle(req):
    m = req.get('method')
    rid = req.get('id')
    if m == 'initialize':
        pv = (req.get('params') or {}).get('protocolVersion', '2025-06-18')
        return {'jsonrpc': '2.0', 'id': rid, 'result': {
            'protocolVersion': pv,
            'capabilities': {'tools': {}},
            'serverInfo': {'name': 'arcus', 'version': '1.0'},
        }}
    if m == 'tools/list':
        return {'jsonrpc': '2.0', 'id': rid, 'result': {'tools': [_ARCUS_TOOL]}}
    if m == 'tools/call':
        p = req.get('params') or {}
        args = p.get('arguments') or {}
        name = p.get('name')
        if name != 'arcus_do':
            return {'jsonrpc': '2.0', 'id': rid, 'result': {
                'content': [{'type': 'text', 'text': json.dumps({'ok': False, 'error': '未知工具 %s' % name}, ensure_ascii=False)}],
                'isError': True}}
        try:
            out = _arcus_do_dispatch(args.get('cmd'), args.get('payload'))
        except Exception as e:
            out = {'ok': False, 'error': '%s: %s' % (type(e).__name__, e)}
        return {'jsonrpc': '2.0', 'id': rid, 'result': {
            'content': [{'type': 'text', 'text': json.dumps(out, ensure_ascii=False)}],
            'isError': not out.get('ok', False)}}
    if m and m.startswith('notifications/'):
        return None
    if rid is not None:
        return {'jsonrpc': '2.0', 'id': rid, 'error': {'code': -32601, 'message': 'method not found: %s' % m}}
    return None


def _arcus_mcp_serve():
    """stdio 主迴圈：一行一個 JSON-RPC 訊息，讀到 EOF 乾淨結束。"""
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except Exception:
            continue
        resp = _arcus_mcp_handle(req)
        if resp is not None:
            _arcus_mcp_send(resp)


if __name__ == '__main__':
    _argv = sys.argv[1:]
    if '--mcp' in _argv:
        _arcus_mcp_serve()
    elif '--index' in _argv:
        _print_index()
    else:
        print('usage: python arcus_core.py [--mcp | --index]')
# === ARCUS ADDON MCP END ===
