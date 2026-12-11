from types import SimpleNamespace

from server import agent_core as core


def test_add_usage_accumulates_tokens():
    u = core.new_usage()
    resp = SimpleNamespace(usage=SimpleNamespace(input_tokens=100, cache_creation_input_tokens=20,
                                                 cache_read_input_tokens=300, output_tokens=50))
    core._add_usage(u, resp)
    core._add_usage(u, SimpleNamespace(usage=None))
    assert u == {"calls": 2, "input": 120, "cache_read": 300, "output": 50}


def test_log_run_line_has_status_time_tools_and_no_query(capsys):
    steps = [{"tool": "search_qa_db", "error": ""}, {"tool": "search_loan_stats", "error": "timeout"}]
    line = core.log_run("librarian", "ok", 3.21, model="m", steps=steps,
                        usage={"calls": 2, "input": 10, "cache_read": 5, "output": 7}, extra="tier=high")
    assert line == ("[agent] librarian ok 3.2s model=m calls=2 tools=search_qa_db,search_loan_stats(오류) "
                    "tokens(in/cache/out)=10/5/7 tier=high")
    assert line in capsys.readouterr().out


def test_log_run_off_is_short():
    assert core.log_run("recommend", "off", 0.0) == "[agent] recommend off 0.0s"
