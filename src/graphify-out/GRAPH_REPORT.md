# Graph Report - src  (2026-12-11)

## Corpus Check
- 25 files · ~42,211 words
- Verdict: corpus is large enough that graph structure adds value.

## Summary
- 708 nodes · 1570 edges · 29 communities (19 shown, 10 thin omitted)
- Extraction: 95% EXTRACTED · 5% INFERRED · 0% AMBIGUOUS · INFERRED: 72 edges (avg confidence: 0.9)
- Token cost: 0 input · 0 output

## Graph Freshness
- Built from commit: `85efcdba`
- Run `git rev-parse HEAD` and compare to check if the graph is stale.
- Run `graphify update .` after code changes (no API cost).

## Community Hubs (Navigation)
- analytics.py
- connect.py
- load_settings
- typer
- session.py
- __main__.py
- teller.py
- PluggyClient
- TellerTokenStore
- tools.py
- chat.py
- pluggy.py
- FinanceAssistant
- _version.py
- ProviderError
- semantic.py
- run_command
- Notice
- _handle_server
- _configure
- OpenFinanceClient
- current
- _handle_chat
- _TextGate
- ChatSession

## God Nodes (most connected - your core abstractions)
1. `Notice` - 31 edges
2. `PluggyClient` - 24 edges
3. `load_settings()` - 24 edges
4. `_configure()` - 23 edges
5. `TellerClient` - 21 edges
6. `current()` - 20 edges
7. `ProviderError` - 17 edges
8. `OpenFinanceClient` - 17 edges
9. `build_base_tools()` - 17 edges
10. `Settings` - 16 edges

## Surprising Connections (you probably didn't know these)
- `_apply_settings()` --uses--> `Settings`  [INFERRED]
  llmopenfinance/__main__.py → llmopenfinance/settings.py
- `_bootstrap()` --uses--> `Settings`  [INFERRED]
  llmopenfinance/__main__.py → llmopenfinance/settings.py
- `_build_assistant()` --uses--> `ChatSession`  [INFERRED]
  llmopenfinance/__main__.py → llmopenfinance/session.py
- `_web_context()` --uses--> `ChatSession`  [INFERRED]
  llmopenfinance/__main__.py → llmopenfinance/session.py
- `_handle_items_add()` --uses--> `ProviderError`  [INFERRED]
  llmopenfinance/__main__.py → llmopenfinance/providers.py

## Import Cycles
- None detected.

## Communities (29 total, 10 thin omitted)

### Community 0 - "analytics.py"
Cohesion: 0.07
Nodes (31): build_system_prompt(), system_prompt(), accounts_overview(), bills_overview(), brl(), build_snapshot(), cashflow(), _confidence() (+23 more)

### Community 1 - "connect.py"
Cohesion: 0.10
Nodes (13): build_page(), build_teller_page(), _js_string(), _json_js(), _make_handler(), do_GET(), do_POST(), _reply() (+5 more)

### Community 2 - "load_settings"
Cohesion: 0.06
Nodes (24): set_home_currency(), _apply_settings(), _bootstrap(), provider_currency(), _app_id(), _check_keys(), _choice(), ConfigError (+16 more)

### Community 3 - "typer"
Cohesion: 0.13
Nodes (13): ask(), chat(), config_cmd(), connect(), describe_cmd(), _handle_models(), items_add(), items_remove() (+5 more)

### Community 4 - "session.py"
Cohesion: 0.13
Nodes (5): has_credentials(), AssistantBuild, set_current(), Settings, ItemResult

### Community 5 - "__main__.py"
Cohesion: 0.10
Nodes (9): _handle_items_list(), _handle_status(), _item_rows(), items_list(), main(), _resolve_language(), _State, status() (+1 more)

### Community 6 - "teller.py"
Cohesion: 0.09
Nodes (8): _error(), normalise_account(), normalise_transaction(), _pluggy_category(), _retry_wait(), TellerClient, TellerError, _to_float()

### Community 7 - "PluggyClient"
Cohesion: 0.07
Nodes (3): PluggyClient, _retry_wait_seconds(), make_client()

### Community 9 - "tools.py"
Cohesion: 0.08
Nodes (20): _ask_data(), build_base_tools(), build_sql_tool(), _cashflow(), _coerce(), _coerce_array(), __getattr__(), _merchants() (+12 more)

### Community 10 - "chat.py"
Cohesion: 0.09
Nodes (13): ToolStatus, create_llm(), _decode_call(), format_tool_results(), is_local(), parse_text_tool_call(), parse_tool_calls(), _quota_switching_allowed() (+5 more)

### Community 14 - "ProviderError"
Cohesion: 0.13
Nodes (4): ProviderError, UnsupportedProductError, _is_transient(), _try()

### Community 15 - "semantic.py"
Cohesion: 0.08
Nodes (16): classify_kind(), keyword_category(), local_category(), map_pluggy_category(), merchant_key(), signed_flow(), strip_accents(), ask_data() (+8 more)

### Community 20 - "Notice"
Cohesion: 0.14
Nodes (12): _connect_items(), _on_item(), _connect_teller(), _on_item(), _handle_connect(), build_assistant(), emit(), Factories (+4 more)

### Community 21 - "_handle_server"
Cohesion: 0.13
Nodes (9): _announce_server(), _bind_failed(), _build_assistant(), _handle_server(), _load_web(), _serve(), ServerOptions, _web_context() (+1 more)

### Community 25 - "_configure"
Cohesion: 0.12
Nodes (3): _configure(), _validate_open_finance(), _validate_provider()

### Community 31 - "OpenFinanceClient"
Cohesion: 0.07
Nodes (7): OpenFinanceClient, _consent_warning(), _sync_accounts(), sync_all(), sync_categories(), sync_item(), SyncReport

### Community 32 - "current"
Cohesion: 0.11
Nodes (13): _factories(), _handle_ask(), _handle_config(), _handle_items_add(), _handle_items_remove(), _llm(), _maybe_sync(), _open_store() (+5 more)

### Community 33 - "_handle_chat"
Cohesion: 0.25
Nodes (4): model_label(), provider_name(), _handle_chat(), _help_text()

### Community 35 - "ChatSession"
Cohesion: 0.14
Nodes (8): _chat_loop(), _handle_describe(), _handle_input(), _process_chat_cmd(), _render_answer(), _tool_specs(), ChatSession, parse_command()

## Knowledge Gaps
- **10 thin communities (<3 nodes) omitted from report** — run `graphify query` to explore isolated nodes.

## Suggested Questions
_Questions this graph is uniquely positioned to answer:_

- **Why does `PluggyClient` connect `PluggyClient` to `connect.py`, `pluggy.py`, `session.py`?**
  _High betweenness centrality (0.084) - this node is a cross-community bridge._
- **Are the 3 inferred relationships involving `PluggyClient` (e.g. with `run_connect_flow()` and `wait_for_item()`) actually correct?**
  _`PluggyClient` has 3 INFERRED edges - model-reasoned connections that need verification._
- **Should `analytics.py` be split into smaller, more focused modules?**
  _Cohesion score 0.07023705004389816 - nodes in this community are weakly interconnected._
- **Why does `TellerClient` connect `teller.py` to `session.py`, `PluggyClient`, `TellerTokenStore`, `ProviderError`, `.from_settings`, `.close`?**
  _High betweenness centrality (0.061) - this node is a cross-community bridge._
- **Should `connect.py` be split into smaller, more focused modules?**
  _Cohesion score 0.09841269841269841 - nodes in this community are weakly interconnected._
- **Why does `OpenFinanceClient` connect `OpenFinanceClient` to `session.py`?**
  _High betweenness centrality (0.050) - this node is a cross-community bridge._
- **Should `load_settings` be split into smaller, more focused modules?**
  _Cohesion score 0.05795918367346939 - nodes in this community are weakly interconnected._