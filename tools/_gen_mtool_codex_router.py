# -*- coding: utf-8 -*-
"""Generate Codex-Windows-ready router + config into MTool folder."""
from __future__ import annotations
from pathlib import Path
import json

DST = Path(r"E:\new wenjianjia\MTool\mtool_llm_router")
DST.mkdir(parents=True, exist_ok=True)

ROUTER = r'''#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""MTool LLM Router with Codex CLI Windows / CCX support."""
from __future__ import annotations
import argparse, json, os, re, sys, time, traceback, urllib.error, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent
DEFAULT_CONFIG = ROOT / "config.json"

def codex_home() -> Path:
    env = os.environ.get("CODEX_HOME")
    return Path(env) if env else Path.home() / ".codex"

def _parse_toml_val(raw: str) -> Any:
    s = raw.strip()
    if s.startswith('"') and s.endswith('"'):
        return bytes(s[1:-1], "utf-8").decode("unicode_escape")
    if s.startswith("'") and s.endswith("'"):
        return s[1:-1]
    if s.lower() in ("true", "false"):
        return s.lower() == "true"
    try:
        return float(s) if "." in s else int(s)
    except ValueError:
        return s

def read_codex_provider_from_disk() -> Dict[str, Any]:
    home = codex_home()
    cfg_path, auth_path = home / "config.toml", home / "auth.json"
    out: Dict[str, Any] = {
        "codex_home": str(home), "config_path": str(cfg_path) if cfg_path.exists() else "",
        "auth_path": str(auth_path) if auth_path.exists() else "",
        "model_provider": "", "model": "", "base_url": "", "wire_api": "responses",
        "api_key": "", "provider_name": "",
    }
    if cfg_path.exists():
        text = cfg_path.read_text(encoding="utf-8", errors="ignore")
        m = re.search(r'(?m)^\s*model_provider\s*=\s*(.+)$', text)
        if m: out["model_provider"] = str(_parse_toml_val(m.group(1)))
        m = re.search(r'(?m)^\s*model\s*=\s*(.+)$', text)
        if m: out["model"] = str(_parse_toml_val(m.group(1)))
        target = out["model_provider"] or "ccx"
        for sec in re.split(r'(?m)^(?=\[)', text):
            head = sec.splitlines()[0].strip() if sec.strip() else ""
            if head not in (f"[model_providers.{target}]", f'[model_providers."{target}"]'):
                continue
            for line in sec.splitlines()[1:]:
                if line.strip().startswith("["): break
                if "=" not in line or line.strip().startswith("#"): continue
                k, v = line.split("=", 1)
                key, val = k.strip(), _parse_toml_val(v)
                if key == "base_url": out["base_url"] = str(val)
                elif key == "wire_api": out["wire_api"] = str(val)
                elif key == "name": out["provider_name"] = str(val)
                elif key == "model" and not out["model"]: out["model"] = str(val)
                elif key == "api_key": out["api_key"] = str(val)
                elif key == "env_key": out["api_key"] = os.environ.get(str(val), out["api_key"])
    if auth_path.exists():
        try:
            auth = json.loads(auth_path.read_text(encoding="utf-8"))
            if isinstance(auth, dict):
                for k in ("OPENAI_API_KEY", "api_key", "access_token", "token"):
                    if auth.get(k):
                        out["api_key"] = str(auth[k]); break
        except Exception:
            pass
    if os.environ.get("CODEX_API_KEY"): out["api_key"] = os.environ["CODEX_API_KEY"]
    if os.environ.get("CCX_ACCESS_KEY"): out["api_key"] = os.environ["CCX_ACCESS_KEY"]
    if os.environ.get("OPENAI_API_KEY"): out["api_key"] = os.environ["OPENAI_API_KEY"]
    appdata = os.environ.get("APPDATA", "")
    envp = Path(appdata) / "ccx-desktop" / ".env" if appdata else None
    if envp and envp.exists():
        try:
            for line in envp.read_text(encoding="utf-8", errors="ignore").splitlines():
                if line.startswith("PROXY_ACCESS_KEY="):
                    out["api_key"] = line.split("=", 1)[1].strip().strip('"')
        except Exception:
            pass
    # agent-config-state may hold injected base url (CCX Desktop)
    st = Path(appdata) / "ccx-desktop" / "agent-config-state" / "codex.json" if appdata else None
    if st and st.exists():
        try:
            js = json.loads(st.read_text(encoding="utf-8"))
            if js.get("injectedBaseUrl") and not out["base_url"]:
                out["base_url"] = str(js["injectedBaseUrl"])
            if js.get("injectedApiKey") and (not out["api_key"] or out["api_key"] in ("PROXY_MANAGED", "ccx-local")):
                out["api_key"] = str(js["injectedApiKey"])
        except Exception:
            pass
    if not out["base_url"]:
        out["base_url"] = "http://127.0.0.1:3688/v1"
    if not out["api_key"] or out["api_key"] == "PROXY_MANAGED":
        # PROXY_MANAGED means CCX manages auth; still need a local access key
        if envp and envp.exists():
            pass
        if not out["api_key"] or out["api_key"] == "PROXY_MANAGED":
            out["api_key"] = os.environ.get("CCX_LOCAL_API_KEY", "ccx-local")
    if not out["model"]: out["model"] = "gpt-5.6-sol"
    if not out["wire_api"]: out["wire_api"] = "responses"
    return out

def apply_codex_windows_provider(cfg: Dict[str, Any]) -> Dict[str, Any]:
    info = read_codex_provider_from_disk()
    providers = cfg.setdefault("providers", {})
    base = (info.get("base_url") or "http://127.0.0.1:3688/v1").rstrip("/")
    if base.endswith("/v1/"): base = base[:-1]
    elif not base.endswith("/v1"): base = base + "/v1"
    models = {
        "default": info.get("model") or "gpt-5.6-sol",
        "sol": "gpt-5.6-sol", "luna": "gpt-5.6-luna", "terra": "gpt-5.6-terra",
        "gpt-5.6-sol": "gpt-5.6-sol", "gpt-5.6-luna": "gpt-5.6-luna", "gpt-5.6-terra": "gpt-5.6-terra",
        "gpt-5.5": "gpt-5.5", "gpt-5.4": "gpt-5.4",
        "mimo-pro": "mimo-v2.5-pro", "mimo": "mimo-v2.5",
        "mimo-v2.5-pro": "mimo-v2.5-pro", "mimo-v2.5": "mimo-v2.5",
    }
    block = {
        "base_url": base, "api_key": info.get("api_key") or "ccx-local",
        "wire_api": info.get("wire_api") or "responses",
        "also_x_api_key": True, "models": models,
        "codex_meta": {
            "codex_home": info.get("codex_home"), "model_provider": info.get("model_provider"),
            "config_path": info.get("config_path"), "source": "windows-codex-cli",
        },
    }
    for name in ("codex", "ccx"):
        user = providers.get(name) or {}
        if user.get("enabled") is False: continue
        merged = dict(block)
        for k in ("base_url", "api_key", "wire_api", "also_x_api_key"):
            if user.get(k) not in (None, "", "AUTO", "auto"):
                merged[k] = user[k]
        mm = dict(models); mm.update(user.get("models") or {}); merged["models"] = mm
        providers[name] = merged
    aliases = cfg.setdefault("aliases", {})
    aliases.setdefault("codex", "codex/default")
    aliases.setdefault("ccx", "ccx/default")
    aliases.setdefault("sol", "codex/sol")
    aliases.setdefault("luna", "codex/luna")
    if cfg.get("prefer_codex_default") or cfg.get("default_model") in (None, "", "codex", "AUTO", "auto"):
        cfg["default_model"] = "codex/default"
    return cfg

def load_config(path: Path) -> Dict[str, Any]:
    if not path.exists():
        raise FileNotFoundError(f"missing config: {path}")
    cfg = json.loads(path.read_text(encoding="utf-8"))
    if cfg.get("enable_codex_windows", True):
        cfg = apply_codex_windows_provider(cfg)
    for name, p in (cfg.get("providers") or {}).items():
        ek = f"MTOOL_ROUTER_{name.upper()}_API_KEY"
        if os.environ.get(ek): p["api_key"] = os.environ[ek]
    if os.environ.get("MTOOL_ROUTER_API_KEY") is not None:
        cfg["api_key"] = os.environ["MTOOL_ROUTER_API_KEY"]
    return cfg

def split_model(model: str, cfg: Dict[str, Any]) -> Tuple[str, str, str]:
    raw = (model or "").strip() or (cfg.get("default_model") or "codex/default")
    aliases = cfg.get("aliases") or {}
    for _ in range(3):
        raw = aliases.get(raw, raw)
    if "/" not in raw:
        for pname, pconf in (cfg.get("providers") or {}).items():
            models = pconf.get("models") or {}
            if raw in models: return pname, models[raw], model
            if raw in models.values(): return pname, raw, model
        if "/" in (cfg.get("default_model") or ""):
            return cfg["default_model"].split("/", 1)[0], raw, model
        raise ValueError(f"cannot parse model: {model}")
    provider, name = raw.split("/", 1)
    providers = cfg.get("providers") or {}
    if provider not in providers:
        raise ValueError(f"unknown provider: {provider}; have {list(providers)}")
    models = providers[provider].get("models") or {}
    return provider, models.get(name, name), model

def list_models(cfg: Dict[str, Any]) -> List[Dict[str, Any]]:
    now = int(time.time()); out=[]
    for pname, pconf in (cfg.get("providers") or {}).items():
        for alias in (pconf.get("models") or {}):
            out.append({"id": f"{pname}/{alias}", "object": "model", "created": now, "owned_by": pname})
    for a, t in (cfg.get("aliases") or {}).items():
        out.append({"id": a, "object": "model", "created": now, "owned_by": f"alias->{t}"})
    return out

def http_json(method: str, url: str, headers: Dict[str, str], body: Optional[Dict[str, Any]]=None, timeout: float=180.0):
    data = None; req_headers=dict(headers)
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        req_headers.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, headers=req_headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read(); ctype = resp.headers.get("Content-Type", "")
            payload = json.loads(raw.decode("utf-8")) if ("application/json" in ctype or raw[:1] in (b"{", b"[")) else {"raw": raw.decode("utf-8", "replace")}
            return resp.status, dict(resp.headers.items()), payload
    except urllib.error.HTTPError as e:
        err = e.read().decode("utf-8", "replace")
        try: payload = json.loads(err)
        except Exception: payload = {"error": {"message": err, "type": "upstream_http_error"}}
        return e.code, dict(e.headers.items()) if e.headers else {}, payload
    except urllib.error.URLError as e:
        return 502, {}, {"error": {"message": f"cannot connect {url}: {e}. Start CCX Desktop / Codex proxy first.", "type": "upstream_connect_error"}}

def messages_to_responses_input(messages: List[Dict[str, Any]]) -> str:
    parts=[]
    for m in messages:
        role = m.get("role") or "user"; content = m.get("content")
        if isinstance(content, list):
            texts=[]
            for c in content:
                if isinstance(c, dict) and c.get("type") in ("text", "input_text"): texts.append(str(c.get("text") or ""))
                elif isinstance(c, str): texts.append(c)
            content = "\n".join(texts)
        else:
            content = "" if content is None else str(content)
        parts.append(f"[{role}]\n{content}")
    return "\n\n".join(parts)

def extract_responses_text(resp: Dict[str, Any]) -> str:
    if not isinstance(resp, dict): return str(resp)
    if isinstance(resp.get("output_text"), str) and resp["output_text"]: return resp["output_text"]
    chunks=[]
    for item in (resp.get("output") or []):
        if not isinstance(item, dict): continue
        content = item.get("content")
        if isinstance(content, list):
            for c in content:
                if isinstance(c, dict):
                    if c.get("type") in ("output_text", "text") and c.get("text"): chunks.append(str(c["text"]))
                    elif isinstance(c.get("text"), dict) and c["text"].get("value"): chunks.append(str(c["text"]["value"]))
        elif isinstance(item.get("text"), str): chunks.append(item["text"])
    if chunks: return "".join(chunks)
    try: return resp["choices"][0]["message"]["content"]
    except Exception: return json.dumps(resp, ensure_ascii=False)

def responses_to_chat_completion(resp: Dict[str, Any], model: str) -> Dict[str, Any]:
    text = extract_responses_text(resp)
    return {
        "id": resp.get("id") or f"chatcmpl-codex-{int(time.time())}",
        "object": "chat.completion", "created": int(time.time()), "model": model,
        "choices": [{"index": 0, "message": {"role": "assistant", "content": text}, "finish_reason": "stop"}],
        "usage": resp.get("usage") or {}, "router": {"wire_api": "responses", "raw_id": resp.get("id")},
    }

def build_upstream_headers(pconf: Dict[str, Any]) -> Dict[str, str]:
    api_key = pconf.get("api_key") or ""
    headers = {"Content-Type": "application/json", "User-Agent": "mtool-llm-router/1.1-codex-windows"}
    if api_key and not str(api_key).startswith("YOUR_"):
        headers["Authorization"] = f"Bearer {api_key}"
        if pconf.get("also_x_api_key", False):
            headers["x-api-key"] = str(api_key)
    return headers

def forward_chat(cfg: Dict[str, Any], payload: Dict[str, Any]) -> Tuple[int, Any]:
    model = payload.get("model") or cfg.get("default_model")
    provider, upstream_model, _ = split_model(str(model), cfg)
    pconf = cfg["providers"][provider]
    base = (pconf.get("base_url") or "").rstrip("/")
    if not base: raise ValueError(f"provider {provider} missing base_url")
    api_key = pconf.get("api_key") or ""
    if not api_key or str(api_key).startswith("YOUR_"):
        raise ValueError(f"provider {provider} missing api_key")
    headers = build_upstream_headers(pconf)
    timeout = float(cfg.get("request_timeout_sec") or 180)
    wire = (pconf.get("wire_api") or "chat").lower()
    if wire in ("responses", "response", "codex"):
        body = {"model": upstream_model, "input": messages_to_responses_input(payload.get("messages") or []), "stream": False}
        if payload.get("max_tokens") is not None: body["max_output_tokens"] = payload.get("max_tokens")
        if payload.get("max_output_tokens") is not None: body["max_output_tokens"] = payload.get("max_output_tokens")
        if payload.get("temperature") is not None: body["temperature"] = payload.get("temperature")
        status, _, resp = http_json("POST", f"{base}/responses", headers, body, timeout=timeout)
        if status >= 400:
            chat_body = dict(payload); chat_body["model"] = upstream_model; chat_body["stream"] = False
            status2, _, resp2 = http_json("POST", f"{base}/chat/completions", headers, chat_body, timeout=timeout)
            if status2 >= 400:
                return status, {"error": {"message": "responses+chat failed", "responses": resp, "chat": resp2, "type": "upstream_error"}}
            if isinstance(resp2, dict):
                resp2 = dict(resp2); resp2["model"] = f"{provider}/{upstream_model}"
                resp2["router"] = {"provider": provider, "upstream_model": upstream_model, "requested": model, "wire_api": "chat_fallback"}
            return status2, resp2
        chat = responses_to_chat_completion(resp if isinstance(resp, dict) else {"raw": resp}, f"{provider}/{upstream_model}")
        chat["router"] = {"provider": provider, "upstream_model": upstream_model, "requested": model, "wire_api": "responses", "base_url": base}
        return status, chat
    body = dict(payload); body["model"] = upstream_model
    if body.get("stream"): body["stream"] = False
    if "openrouter.ai" in base:
        headers["HTTP-Referer"] = "https://localhost/mtool-llm-router"; headers["X-Title"] = "mtool-llm-router"
    status, _, resp = http_json("POST", f"{base}/chat/completions", headers, body, timeout=timeout)
    if status >= 400: return status, resp
    if isinstance(resp, dict):
        resp = dict(resp); resp["model"] = f"{provider}/{upstream_model}"
        resp["router"] = {"provider": provider, "upstream_model": upstream_model, "requested": model, "wire_api": "chat"}
    return status, resp

def build_translate_messages(texts, source_lang, target_lang, glossary, system_prompt):
    lines = [f"[{i}] {t}" for i, t in enumerate(texts)]
    user = f"源语言: {source_lang}\n目标语言: {target_lang}\n"
    if glossary:
        user += "术语表:\n" + "\n".join(f"{k} => {v}" for k, v in glossary.items()) + "\n"
    user += '请逐条翻译下面编号文本。输出必须是 JSON 数组字符串，长度与输入相同，例如 ["译文0","译文1"]。不要输出其它内容。\n\n' + "\n".join(lines)
    return [{"role": "system", "content": system_prompt}, {"role": "user", "content": user}]

def parse_translate_output(content: str, n: int):
    text = content.strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.startswith("json"): text = text[4:].strip()
    try:
        data = json.loads(text)
        if isinstance(data, list) and len(data) == n: return [str(x) for x in data]
    except Exception: pass
    l, r = text.find("["), text.rfind("]")
    if l >= 0 and r > l:
        try:
            data = json.loads(text[l:r+1])
            if isinstance(data, list) and len(data) == n: return [str(x) for x in data]
        except Exception: pass
    if n == 1: return [text]
    parts = [ln for ln in text.splitlines() if ln.strip()]
    if len(parts) == n:
        out=[]
        for i,p in enumerate(parts):
            pref=f"[{i}]"
            out.append(p[len(pref):].strip() if p.startswith(pref) else p.strip())
        return out
    raise ValueError(f"cannot parse translations n={n}: {text[:300]}")

def do_translate(cfg, payload):
    texts = payload.get("texts") or payload.get("text")
    if isinstance(texts, str): texts=[texts]
    if not isinstance(texts, list) or not texts: raise ValueError("texts required")
    texts=[str(t) for t in texts]
    source_lang = payload.get("source_lang") or payload.get("from") or "ja"
    target_lang = payload.get("target_lang") or payload.get("to") or "zh-CN"
    glossary = payload.get("glossary") or {}
    model = payload.get("model") or cfg.get("default_model")
    tcfg = cfg.get("translate") or {}
    system_prompt = payload.get("system_prompt") or tcfg.get("system_prompt") or "Translate accurately."
    messages = build_translate_messages(texts, source_lang, target_lang, glossary, system_prompt)
    chat_body = {"model": model, "messages": messages, "temperature": payload.get("temperature", tcfg.get("temperature", 0.2)), "max_tokens": payload.get("max_tokens", tcfg.get("max_tokens", 2048))}
    status, resp = forward_chat(cfg, chat_body)
    if status >= 400: raise RuntimeError(json.dumps(resp, ensure_ascii=False))
    content = resp["choices"][0]["message"]["content"]
    translated = parse_translate_output(content, len(texts))
    return {"object":"translate.result","model":resp.get("model"),"source_lang":source_lang,"target_lang":target_lang,"texts":texts,"translations":translated,"pairs":[{"src":s,"dst":d} for s,d in zip(texts, translated)],"usage":resp.get("usage"),"router":resp.get("router")}

class Handler(BaseHTTPRequestHandler):
    cfg: Dict[str, Any] = {}
    def log_message(self, fmt, *args): sys.stderr.write("[router] " + (fmt % args) + "\n")
    def _read_json(self):
        n=int(self.headers.get("Content-Length") or 0)
        if n<=0: return {}
        return json.loads(self.rfile.read(n).decode("utf-8"))
    def _send(self, status, payload):
        body=json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Authorization, Content-Type")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.end_headers(); self.wfile.write(body)
    def _auth_ok(self):
        expected=(self.cfg.get("api_key") or "").strip()
        if not expected: return True
        auth=self.headers.get("Authorization") or ""
        return auth.startswith("Bearer ") and auth[7:].strip()==expected
    def do_OPTIONS(self): self._send(204, {})
    def do_GET(self):
        path=urlparse(self.path).path.rstrip("/") or "/"
        if path in ("/","/health"):
            p=(self.cfg.get("providers") or {}).get("codex") or {}
            self._send(200, {"ok":True,"service":"mtool-llm-router","default_model":self.cfg.get("default_model"),"providers":list((self.cfg.get("providers") or {}).keys()),"aliases":self.cfg.get("aliases") or {},"codex_windows":{"base_url":p.get("base_url"),"wire_api":p.get("wire_api"),"model_default":(p.get("models") or {}).get("default"),"meta":p.get("codex_meta")},"endpoints":["GET /health","GET /v1/models","GET /v1/codex/status","POST /v1/chat/completions","POST /v1/translate","POST /v1/mtool/session"]})
            return
        if path=="/v1/codex/status":
            info=read_codex_provider_from_disk(); base=(info.get("base_url") or "").rstrip("/")
            probe={"reachable":False}
            if base:
                st,_,body=http_json("GET", f"{base}/models", build_upstream_headers({"api_key":info.get("api_key"),"also_x_api_key":True}), None, timeout=5)
                probe={"reachable": st<500, "status": st, "body_preview": str(body)[:300]}
            self._send(200, {"codex": info, "probe": probe}); return
        if path=="/v1/models":
            if not self._auth_ok(): self._send(401, {"error":{"message":"Unauthorized","type":"auth_error"}}); return
            self._send(200, {"object":"list","data":list_models(self.cfg)}); return
        self._send(404, {"error":{"message":f"Not found: {path}","type":"not_found"}})
    def do_POST(self):
        path=urlparse(self.path).path.rstrip("/") or "/"
        if not self._auth_ok(): self._send(401, {"error":{"message":"Unauthorized","type":"auth_error"}}); return
        try: payload=self._read_json()
        except Exception as e:
            self._send(400, {"error":{"message":f"Invalid JSON: {e}","type":"invalid_request"}}); return
        try:
            if path=="/v1/chat/completions":
                st, resp = forward_chat(self.cfg, payload); self._send(st, resp); return
            if path in ("/v1/translate","/translate"):
                self._send(200, do_translate(self.cfg, payload)); return
            if path in ("/v1/mtool/session","/mtool/session"):
                session_dir=ROOT/"sessions"; session_dir.mkdir(exist_ok=True)
                ts=time.strftime("%Y%m%d_%H%M%S"); out=session_dir/f"session_{ts}.json"
                out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
                (session_dir/"latest.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
                self._send(200, {"ok":True,"saved":str(out),"count":payload.get("count")}); return
            self._send(404, {"error":{"message":f"Not found: {path}","type":"not_found"}})
        except ValueError as e:
            self._send(400, {"error":{"message":str(e),"type":"invalid_request"}})
        except Exception as e:
            self._send(500, {"error":{"message":str(e),"type":"router_error","trace":traceback.format_exc(limit=3)}})

def main(argv=None):
    ap=argparse.ArgumentParser(description="MTool LLM Router (Codex Windows)")
    ap.add_argument("--config", default=str(DEFAULT_CONFIG))
    ap.add_argument("--host", default=None); ap.add_argument("--port", type=int, default=None)
    ap.add_argument("--print-codex", action="store_true")
    args=ap.parse_args(argv)
    if args.print_codex:
        print(json.dumps(read_codex_provider_from_disk(), ensure_ascii=False, indent=2)); return 0
    cfg=load_config(Path(args.config))
    host=args.host or cfg.get("host") or "127.0.0.1"; port=int(args.port or cfg.get("port") or 8787)
    Handler.cfg=cfg
    server=ThreadingHTTPServer((host, port), Handler)
    print(f"mtool-llm-router listening on http://{host}:{port}")
    print(f"default_model = {cfg.get('default_model')}")
    codex=(cfg.get("providers") or {}).get("codex") or {}
    if codex: print(f"codex/ccx => {codex.get('base_url')} wire={codex.get('wire_api')} model={(codex.get('models') or {}).get('default')}")
    print("try: GET /v1/codex/status   models: codex/default sol luna")
    try: server.serve_forever()
    except KeyboardInterrupt: print("\nbye")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
'''

cfg = {
  "host": "127.0.0.1",
  "port": 8787,
  "api_key": "",
  "enable_codex_windows": True,
  "prefer_codex_default": True,
  "default_model": "codex/default",
  "request_timeout_sec": 180,
  "providers": {
    "codex": {
      "base_url": "AUTO",
      "api_key": "AUTO",
      "wire_api": "responses",
      "also_x_api_key": True,
      "models": {
        "default": "gpt-5.6-sol",
        "sol": "gpt-5.6-sol",
        "luna": "gpt-5.6-luna",
        "terra": "gpt-5.6-terra",
        "gpt-5.6-sol": "gpt-5.6-sol",
        "gpt-5.6-luna": "gpt-5.6-luna",
        "mimo-pro": "mimo-v2.5-pro",
        "mimo": "mimo-v2.5"
      }
    },
    "ccx": {
      "base_url": "AUTO",
      "api_key": "AUTO",
      "wire_api": "responses",
      "also_x_api_key": True,
      "models": {
        "default": "gpt-5.6-sol",
        "sol": "gpt-5.6-sol",
        "luna": "gpt-5.6-luna"
      }
    },
    "deepseek": {
      "base_url": "https://api.deepseek.com/v1",
      "api_key": "YOUR_DEEPSEEK_KEY",
      "wire_api": "chat",
      "models": {"deepseek-chat": "deepseek-chat", "deepseek-reasoner": "deepseek-reasoner"}
    },
    "openai": {
      "base_url": "https://api.openai.com/v1",
      "api_key": "YOUR_OPENAI_KEY",
      "wire_api": "chat",
      "models": {"gpt-4o-mini": "gpt-4o-mini", "gpt-4o": "gpt-4o"}
    },
    "siliconflow": {
      "base_url": "https://api.siliconflow.cn/v1",
      "api_key": "YOUR_SILICONFLOW_KEY",
      "wire_api": "chat",
      "models": {"qwen": "Qwen/Qwen2.5-14B-Instruct", "deepseek-v3": "deepseek-ai/DeepSeek-V3"}
    },
    "openrouter": {
      "base_url": "https://openrouter.ai/api/v1",
      "api_key": "YOUR_OPENROUTER_KEY",
      "wire_api": "chat",
      "models": {"claude": "anthropic/claude-3.5-sonnet", "gemini": "google/gemini-2.0-flash-001"}
    },
    "ollama": {
      "base_url": "http://127.0.0.1:11434/v1",
      "api_key": "ollama",
      "wire_api": "chat",
      "models": {"qwen2.5": "qwen2.5:14b", "sakura": "sakura-galtrans-v3"}
    },
    "lmstudio": {
      "base_url": "http://127.0.0.1:1234/v1",
      "api_key": "lm-studio",
      "wire_api": "chat",
      "models": {"local": "local-model"}
    }
  },
  "aliases": {
    "default": "codex/default",
    "codex": "codex/default",
    "ccx": "ccx/default",
    "sol": "codex/sol",
    "luna": "codex/luna",
    "fast": "codex/luna",
    "strong": "codex/sol",
    "local": "ollama/qwen2.5",
    "sakura": "ollama/sakura",
    "cheap": "siliconflow/qwen"
  },
  "translate": {
    "system_prompt": "你是专业的日文/英文游戏本地化译者。要求：\n1. 只输出译文，不要解释。\n2. 保留原文中的占位符、控制符、换行、引号风格、代码标记（如 \\n、%s、{0}、\\N[1]、\\C[2]、<name> 等）。\n3. 专有名词保持前后一致；若提供术语表必须遵守。\n4. 语气自然，适合游戏对话，不要机器翻译腔。\n5. 不要翻译角色名/变量标签本身，除非术语表要求。",
    "temperature": 0.2,
    "max_tokens": 2048
  }
}

(DST / "router.py").write_text(ROUTER, encoding="utf-8")
(DST / "config.json").write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
(DST / "config.example.json").write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
readme = """# Codex CLI Windows 支持

默认走本机 Codex/CCX：

- 自动读取 `%USERPROFILE%\\.codex\\config.toml`
- 自动读取 `auth.json` / CCX Desktop `PROXY_ACCESS_KEY`
- `wire_api=responses`（Codex 协议），失败时回退 `chat/completions`

## 启动

1. 先启动 CCX Desktop（端口通常 3688；Codex 也可能是 15721）
2. `启动CustomLLM路由.bat` 或 `python router.py`
3. 检查：`python router.py --print-codex`
4. `curl http://127.0.0.1:8787/v1/codex/status`

## 模型

- `codex/default` / `codex` / `sol` / `luna`
- MTool 面板里 model 填 `codex` 或 `sol` 即可
"""
(DST / "README_CODEX.md").write_text(readme, encoding="utf-8")
print("written", DST)
print("router bytes", (DST/"router.py").stat().st_size)
print("config default", cfg["default_model"])
