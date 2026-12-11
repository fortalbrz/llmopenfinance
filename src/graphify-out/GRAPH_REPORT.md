# Graph Report - src  (2026-12-11)

## Corpus Check
- 20 files · ~32,309 words
- Verdict: corpus is large enough that graph structure adds value.

## Summary
- 725 nodes · 1741 edges · 51 communities (30 shown, 21 thin omitted)
- Extraction: 94% EXTRACTED · 6% INFERRED · 0% AMBIGUOUS · INFERRED: 97 edges (avg confidence: 0.9)
- Token cost: 0 input · 0 output

## Graph Freshness
- Built from commit: `176791cb`
- Run `git rev-parse HEAD` and compare to check if the graph is stale.
- Run `graphify update .` after code changes (no API cost).

## Community Hubs (Navigation)
- analytics.py
- connect.py
- FinanceStore
- typer
- session.py
- __main__.py
- Any
- PluggyClient
- sync.py
- ToolRegistry
- chat.py
- create_app
- FinanceAssistant
- ItemRow
- PluggyError
- categorize.py
- Notice
- agent.py
- web_stream.py
- web.py
- show_notice
- _handle_server
- store.py
- _say
- _configure
- _host_address
- _parse
- _sync_worker
- _guard
- WebContext
- SyncReport
- _factories
- build_assistant
- _TextGate
- Any
- t
- _open_store
- serve
- _LiveView
- _chat_events
- prompt_label
- .upsert_categories
- item_result
- _run_web_command

## God Nodes (most connected - your core abstractions)
1. `t()` - 94 edges
2. `Notice` - 33 edges
3. `FinanceStore` - 30 edges
4. `PluggyClient` - 29 edges
5. `show_notice()` - 23 edges
6. `create_app()` - 21 edges
7. `_configure()` - 18 edges
8. `sync_item()` - 18 edges
9. `ChatSession` - 17 edges
10. `_handle_chat()` - 16 edges

## Surprising Connections (you probably didn't know these)
- `_pluggy_client()` --uses--> `PluggyClient`  [INFERRED]
  src/llmopenfinance/__main__.py → src/llmopenfinance/pluggy.py
- `_build_assistant()` --uses--> `ChatSession`  [INFERRED]
  src/llmopenfinance/__main__.py → src/llmopenfinance/session.py
- `_handle_input()` --uses--> `ChatSession`  [INFERRED]
  src/llmopenfinance/__main__.py → src/llmopenfinance/session.py
- `_chat_loop()` --uses--> `ChatSession`  [INFERRED]
  src/llmopenfinance/__main__.py → src/llmopenfinance/session.py
- `_web_context()` --uses--> `ChatSession`  [INFERRED]
  src/llmopenfinance/__main__.py → src/llmopenfinance/session.py

## Import Cycles
- None detected.

## Communities (51 total, 21 thin omitted)

### Community 0 - "analytics.py"
Cohesion: 0.07
Nodes (36): accounts_overview(), bills_overview(), brl(), build_snapshot(), cashflow(), _confidence(), detect_subscriptions(), find_recurring() (+28 more)

### Community 1 - "connect.py"
Cohesion: 0.06
Nodes (18): build_page(), _js_string(), _make_handler(), do_GET(), do_POST(), _reply(), run_connect_flow(), _Session (+10 more)

### Community 3 - "typer"
Cohesion: 0.15
Nodes (10): ask(), chat(), connect(), items_add(), items_list(), items_remove(), server(), status() (+2 more)

### Community 5 - "__main__.py"
Cohesion: 0.11
Nodes (11): model_label(), _build_assistant(), _handle_ask(), _handle_chat(), _help_text(), _load_web(), main(), _maybe_sync() (+3 more)

### Community 6 - "Any"
Cohesion: 0.17
Nodes (9): account_row(), bill_row(), investment_row(), loan_row(), local_date(), _raw(), to_float(), to_int() (+1 more)

### Community 8 - "sync.py"
Cohesion: 0.13
Nodes (7): _consent_warning(), ItemResult, _sync_accounts(), sync_all(), sync_categories(), sync_item(), _try()

### Community 9 - "ToolRegistry"
Cohesion: 0.12
Nodes (6): format_tool_results(), _coerce(), to_json(), ToolRegistry, ToolResult, validate_arguments()

### Community 10 - "chat.py"
Cohesion: 0.16
Nodes (7): _decode_call(), parse_text_tool_call(), parse_tool_calls(), stream_turn(), TextDelta, ToolCallsReady, ToolCall

### Community 11 - "create_app"
Cohesion: 0.17
Nodes (10): parse_command(), create_app(), chat(), http_error(), sync(), unexpected_error(), _http_error_text(), json_error() (+2 more)

### Community 13 - "ItemRow"
Cohesion: 0.15
Nodes (9): _detail_cells(), _detail_headers(), _item_line(), item_list(), ItemRow, _items_fit(), _items_table(), _show_items() (+1 more)

### Community 14 - "PluggyError"
Cohesion: 0.12
Nodes (5): _error_from_response(), PluggyError, _retry_wait_seconds(), run_sync(), _is_transient()

### Community 15 - "categorize.py"
Cohesion: 0.14
Nodes (7): classify_kind(), keyword_category(), local_category(), map_pluggy_category(), merchant_key(), signed_flow(), strip_accents()

### Community 16 - "Notice"
Cohesion: 0.16
Nodes (5): _process_chat_cmd(), ChatSession, _history_notices(), Notice, run_command()

### Community 17 - "agent.py"
Cohesion: 0.16
Nodes (5): build_system_prompt(), system_prompt(), ToolStatus, format_date(), ToolSpec

### Community 18 - "web_stream.py"
Cohesion: 0.21
Nodes (5): _Abort, _ndjson(), _ndjson_lines(), _ndjson_stream(), _ReleaseOnce

### Community 19 - "web.py"
Cohesion: 0.16
Nodes (3): new_token(), _sync_force(), _token_matches()

### Community 20 - "show_notice"
Cohesion: 0.19
Nodes (8): wait_for_item(), _connect_items(), _on_item(), _handle_connect(), _handle_items_add(), _pluggy_client(), version_cmd(), show_notice()

### Community 21 - "_handle_server"
Cohesion: 0.21
Nodes (6): _announce_server(), _bind_failed(), _handle_server(), _serve(), ServerOptions, _web_context()

### Community 23 - "store.py"
Cohesion: 0.23
Nodes (3): dig(), item_row(), parse_timestamp()

### Community 24 - "_say"
Cohesion: 0.23
Nodes (6): banner(), _clean(), data_counts(), interactive(), _say(), _styled()

### Community 26 - "_host_address"
Cohesion: 0.22
Nodes (4): _host_address(), is_loopback_host(), normalize_host(), server_url()

### Community 27 - "_parse"
Cohesion: 0.25
Nodes (4): _parse(), render_answer(), _render_live(), _render_plain()

### Community 28 - "_sync_worker"
Cohesion: 0.24
Nodes (5): _command_events(), _notice_event(), _progress_event(), _sync_worker(), _WorkerDone

### Community 29 - "_guard"
Cohesion: 0.22
Nodes (5): check_request(), _guard(), host_allowed(), is_wildcard_host(), _login()

### Community 30 - "WebContext"
Cohesion: 0.24
Nodes (3): Factories, _after_sync(), WebContext

### Community 32 - "_factories"
Cohesion: 0.22
Nodes (4): create_llm(), _factories(), _llm(), _run_sync()

### Community 33 - "build_assistant"
Cohesion: 0.25
Nodes (5): is_local(), provider_name(), AssistantBuild, build_assistant(), emit()

### Community 35 - "Any"
Cohesion: 0.28
Nodes (4): _chat_loop(), _handle_input(), _item_rows(), _render_answer()

### Community 36 - "t"
Cohesion: 0.25
Nodes (3): t(), _warn_once(), _sync_events()

### Community 37 - "_open_store"
Cohesion: 0.25
Nodes (4): _handle_items_list(), _handle_items_remove(), _handle_status(), _open_store()

## Knowledge Gaps
- **21 thin communities (<3 nodes) omitted from report** — run `graphify query` to explore isolated nodes.

## Suggested Questions
_Questions this graph is uniquely positioned to answer:_

- **Why does `t()` connect `t` to `analytics.py`, `connect.py`, `typer`, `session.py`, `__main__.py`, `sync.py`, `ToolRegistry`, `chat.py`, `create_app`, `FinanceAssistant`, `ItemRow`, `PluggyError`, `Notice`, `agent.py`, `web_stream.py`, `web.py`, `show_notice`, `_handle_server`, `ui.py`, `_say`, `_configure`, `_parse`, `_sync_worker`, `_guard`, `build_assistant`, `Any`, `_open_store`, `_LiveView`, `item_result`?**
  _High betweenness centrality (0.316) - this node is a cross-community bridge._
- **Are the 3 inferred relationships involving `Notice` (e.g. with `show_notice()` and `_notice_event()`) actually correct?**
  _`Notice` has 3 INFERRED edges - model-reasoned connections that need verification._
- **Should `analytics.py` be split into smaller, more focused modules?**
  _Cohesion score 0.06594594594594595 - nodes in this community are weakly interconnected._
- **Why does `FinanceStore` connect `FinanceStore` to `_open_store`, `__main__.py`, `Any`, `sync.py`, `.upsert_categories`, `.close`, `store.py`?**
  _High betweenness centrality (0.082) - this node is a cross-community bridge._
- **Are the 4 inferred relationships involving `FinanceStore` (e.g. with `_sync_accounts()` and `sync_all()`) actually correct?**
  _`FinanceStore` has 4 INFERRED edges - model-reasoned connections that need verification._
- **Should `connect.py` be split into smaller, more focused modules?**
  _Cohesion score 0.06448202959830866 - nodes in this community are weakly interconnected._
- **Why does `PluggyClient` connect `PluggyClient` to `connect.py`, `session.py`, `__main__.py`, `sync.py`, `.close`, `PluggyError`, `.from_env`, `.__init__`, `.__enter__`, `show_notice`?**
  _High betweenness centrality (0.069) - this node is a cross-community bridge._