"""Saved errors and logs hold our own messages, never exception or source text."""

import io
import json
import subprocess
import sys
from copy import deepcopy
from pathlib import Path

import pyshacl
import pytest
import requests
from rdflib import Graph, Literal, URIRef
from rdflib.namespace import RDF

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "tests" / "fixtures" / "first-party-pilot"
sys.path.insert(0, str(ROOT / "scripts"))

import career_discovery_monitor  # noqa: E402
import first_party_pilot  # noqa: E402
import first_party_sources as fps  # noqa: E402
import job_identity  # noqa: E402
import live_records  # noqa: E402
import promote_jobs_snapshot  # noqa: E402
import rdf_utils  # noqa: E402
import source_progress  # noqa: E402
import task41_review  # noqa: E402
import task42_discovery  # noqa: E402
import task42_nightly  # noqa: E402
from live_sources import LivePipelineError  # noqa: E402

SOURCE_KEY = "first-party-sap"
SELECTMINDS_KEY = "first-party-stanford-university-school-of-medicine"
MARKER = "sentinel-value"
ADDRESS = f"https://{MARKER}.example/jobs?app_key=fake-app-key"
# urllib quotes the host of this link in its ValueError.
MALFORMED_LINK = f"https://{MARKER}\u2100.example/jobs/1"


def assert_clean(text):
    for value in (MARKER, "fake-app-key", "://"):
        assert value not in text


def follow_malformed_link(*_args, **_kwargs):
    source = fps.load_first_party_sources()[SELECTMINDS_KEY]
    fps._SelectMindsListingParser(source, "1").feed(
        f'<a class="job_link" href="{MALFORMED_LINK}">Job</a>'
    )


def fake_response(status=200, body=None):
    response = requests.Response()
    response.status_code = status
    response.url = ADDRESS
    response.raw = io.BytesIO()

    def broken_body(chunk_size=65536):
        raise requests.exceptions.ChunkedEncodingError(f"connection lost: {ADDRESS}")
        yield b""

    response.iter_content = broken_body if body is None else lambda chunk_size=65536: iter([body])
    return response


def fake_request(failure, oversized=b""):
    def request(*_args, **_kwargs):
        if failure == "connect":
            raise requests.ConnectionError(f"Max retries exceeded with url: {ADDRESS}")
        return fake_response(body=oversized if failure == "oversized" else None)
    return request


FAILURES = {
    "connect": "ConnectionError:request-failed",
    "body": "ChunkedEncodingError:request-failed",
}


def run_worker(monkeypatch, tmp_path, run_pipeline):
    monkeypatch.setattr(task42_nightly, "run_pipeline", run_pipeline)
    output = tmp_path / "result.json"
    task42_nightly._source_worker(SOURCE_KEY, str(output))
    return output.read_text(encoding="utf-8")


def test_source_worker_omits_malformed_link_text(monkeypatch, tmp_path):
    with pytest.raises(ValueError, match=MARKER):
        follow_malformed_link()
    saved = run_worker(monkeypatch, tmp_path, follow_malformed_link)
    assert json.loads(saved)["error"].startswith("ValueError: ")
    assert_clean(saved)


def test_source_worker_keeps_our_own_messages(monkeypatch, tmp_path):
    def run_pipeline(**_kwargs):
        raise LivePipelineError("source failed safely: HTTP 403")

    saved = run_worker(monkeypatch, tmp_path, run_pipeline)
    assert json.loads(saved)["error"] == "LivePipelineError: source failed safely: HTTP 403"


@pytest.mark.parametrize("failure,expected", [
    ("status", "HTTP 403"),
    ("connect", "ConnectionError"),
    ("body", "ChunkedEncodingError"),
])
def test_employer_request_failures_reach_the_saved_record_clean(
    monkeypatch, tmp_path, failure, expected,
):
    source = fps.load_first_party_sources()[SOURCE_KEY]
    monkeypatch.setattr(requests, "get", (
        (lambda *_args, **_kwargs: fake_response(403))
        if failure == "status" else fake_request(failure)
    ))
    saved = run_worker(
        monkeypatch, tmp_path, lambda **_kwargs: fps._fetch_body(source, source.endpoint)
    )
    assert expected in json.loads(saved)["error"]
    assert_clean(saved)


def test_worker_error_keeps_the_errno_but_not_the_path(monkeypatch, tmp_path):
    def run_pipeline(**_kwargs):
        raise FileNotFoundError(2, "No such file", ADDRESS)

    saved = run_worker(monkeypatch, tmp_path, run_pipeline)
    assert json.loads(saved)["error"] == "FileNotFoundError ENOENT: unexpected failure"


def test_worker_error_keeps_the_identity_history_message(monkeypatch, tmp_path):
    history = tmp_path / "identity-history.json"
    history.write_text("{}", encoding="utf-8")
    saved = run_worker(
        monkeypatch, tmp_path, lambda **_kwargs: job_identity.load_history(history)
    )
    assert json.loads(saved)["error"] == "JobIdentityError: Invalid job identity history"


# Runs in its own interpreter so that real worker and main-process output is seen.
UNEXPECTED = """
import runpy, sys, tempfile
from pathlib import Path
sys.path.insert(0, {scripts!r})
import live_sources, requests, task42_nightly

def fail(*_args, **_kwargs):
    try:
        raise requests.ConnectionError("cause " + {address!r})
    except requests.ConnectionError as exc:
        raise TypeError("unexpected " + {address!r}) from exc

def worker(key, output):
    task42_nightly.run_pipeline = fail
    task42_nightly._source_worker(key, output)

def fetch(batch, _sources, _timeout):
    folder = Path({folder!r}) / "workers"
    folder.mkdir()
    return task42_nightly.execute_process_batch(batch, folder, worker=worker)

if __name__ == "__main__":
    if {where!r} == "main":
        live_sources.load_production_source_registry = fail
        sys.argv = ["task42_nightly.py", "--live"]
        runpy.run_path({scripts!r} + "/task42_nightly.py", run_name="__main__")
    if {where!r} == "replay":
        task42_nightly._replay_source = fail
        fetch = lambda batch, *_args: {{key: {{"error": None, "rawPayload": {{}}}} for key in batch}}
        sys.excepthook = task42_nightly.source_progress.print_unexpected
    task42_nightly.run_nightly(
        runtime_dir=Path({folder!r}) / "runtime", selected_source={source!r},
        batch_executor=fetch, monitor_runner=lambda **_kwargs: {{"counts": {{"pages": 68}}}},
    )
"""


@pytest.mark.parametrize("where,exit_code", [("main", 1), ("replay", 1), ("worker", 0)])
def test_unexpected_exceptions_print_no_text_and_keep_the_exit_code(tmp_path, where, exit_code):
    script = tmp_path / "driver.py"
    folder = tmp_path / "saved"
    folder.mkdir()
    script.write_text(UNEXPECTED.format(
        scripts=str(ROOT / "scripts"), address=ADDRESS, folder=str(folder),
        where=where, source=SOURCE_KEY,
    ), encoding="utf-8")
    done = subprocess.run([sys.executable, str(script)], capture_output=True, text=True, timeout=120)
    assert done.returncode == exit_code, done.stderr
    assert_clean(done.stdout)
    assert_clean(done.stderr)
    assert "Unexpected TypeError" in done.stderr
    assert "driver.py:" in done.stderr
    assert "ConnectionError" not in done.stderr
    assert "raise " not in done.stderr
    saved = {path.name: path.read_text(encoding="utf-8") for path in folder.rglob("*") if path.is_file()}
    for text in saved.values():
        assert_clean(text)
    if where == "worker":
        # As before, a crashed worker is one failed source; the run continues.
        assert '"status": "worker-failure"' in done.stdout
        row = json.loads(saved["nightly-run.json"])["sourceResults"][0]
        assert row["status"] == "isolated-failure"
        assert row["error"] == "invalid source worker result: ValueError"


def test_crashed_worker_still_exits_with_one(monkeypatch, tmp_path):
    def run_pipeline(**_kwargs):
        raise TypeError(ADDRESS)

    with pytest.raises(SystemExit) as caught:
        run_worker(monkeypatch, tmp_path, run_pipeline)
    assert caught.value.code == 1
    assert not (tmp_path / "result.json").exists()


@pytest.mark.parametrize("header,expected", [
    (None, None),
    ("60", "60"),
    (" 007 ", "7"),
    ("Fri, 31 Dec 2027 23:59:59 GMT", "Fri, 31 Dec 2027 23:59:59 GMT"),
    ("Friday, 31-Dec-27 23:59:59 GMT", "Fri, 31 Dec 2027 23:59:59 GMT"),
    ("Fri Dec 31 23:59:59 2027", "Fri, 31 Dec 2027 23:59:59 GMT"),
    ("-1", "invalid"),
    ("1.5", "invalid"),
    ("", "invalid"),
    ("9" * 5000, "invalid"),
    ("Fri, 31 Dec 9999 23:59:59 -2300", "invalid"),
    (f"60 {ADDRESS}", "invalid"),
])
def test_saved_retry_after_is_seconds_a_date_or_invalid(monkeypatch, tmp_path, header, expected):
    source = fps.load_first_party_sources()["first-party-accenture"]
    response = fake_response(429)
    if header is not None:
        response.headers["Retry-After"] = header
    session = requests.Session()
    monkeypatch.setattr(session, "request", lambda *_args, **_kwargs: response)
    progress = tmp_path / "progress.json"
    source_progress.configure(progress)
    try:
        with pytest.raises(fps.FirstPartySourceError, match="HTTP 429"):
            fps._workday_request_once(source, session, "GET", source.endpoint)
    finally:
        source_progress._path = None
    saved = progress.read_text(encoding="utf-8")
    assert json.loads(saved)["failureRetryAfter"] == expected
    assert json.loads(saved)["retryAfter"] == expected
    assert_clean(saved)


def test_replay_failure_omits_malformed_link_text(monkeypatch, tmp_path):
    monkeypatch.setattr(task42_nightly, "_replay_source", follow_malformed_link)
    runtime = tmp_path / "runtime"
    summary = task42_nightly.run_nightly(
        runtime_dir=runtime,
        selected_source=SOURCE_KEY,
        batch_executor=lambda *_args: {
            SOURCE_KEY: {"error": None, "rawPayload": {}, "status": "fetched"},
        },
        monitor_runner=lambda **_kwargs: {"counts": {"pages": 68}},
    )
    row = summary["sourceResults"][0]
    assert row["status"] == "isolated-failure"
    assert row["error"].startswith("replay failed: ValueError: ")
    assert_clean((runtime / "nightly-run.json").read_text(encoding="utf-8"))


def test_nightly_log_names_only_the_type_of_other_errors(monkeypatch, capsys):
    monkeypatch.setattr(task42_nightly, "run_nightly", follow_malformed_link)
    assert task42_nightly.main(["--live"]) == 1
    logged = capsys.readouterr().err
    assert "failed before publication: ValueError" in logged
    assert_clean(logged)


@pytest.mark.parametrize("failure", FAILURES)
def test_careers_monitor_errors_omit_exception_text(tmp_path, failure):
    output = tmp_path / "run.json"
    run = career_discovery_monitor.run_monitor(output=output, fetcher=fake_request(failure))
    assert {row["change"] for row in run["pages"]} == {"unreachable"}
    assert {row["retrievalError"] for row in run["pages"]} == {FAILURES[failure]}


def test_careers_monitor_keeps_its_byte_cap_message(tmp_path):
    cap = career_discovery_monitor.MAX_RESPONSE_BYTES
    run = career_discovery_monitor.run_monitor(
        output=tmp_path / "run.json", fetcher=fake_request("oversized", b"x" * (cap + 1)),
    )
    assert {row["retrievalError"] for row in run["pages"]} == {
        f"DiscoveryMonitorError:response-exceeded-{cap}-byte-cap"
    }


@pytest.mark.parametrize("failure", [*FAILURES, "oversized"])
@pytest.mark.parametrize("probe", ["page", "secondary", "supplement"])
def test_discovery_errors_omit_exception_text(monkeypatch, probe, failure):
    cap = task42_discovery.MAX_RESPONSE_BYTES
    request = fake_request(failure, b"x" * (cap + 1))
    monkeypatch.setattr(requests, "get", request)
    monkeypatch.setattr(requests, "request", request)
    monkeypatch.setattr(requests.Session, "get", request)
    page = "https://careers.example/"
    result = {
        "page": lambda: task42_discovery.inspect_page({"careersPage": page, "identifier": "Q1"}),
        "secondary": lambda: task42_discovery._secondary_probe(page),
        "supplement": lambda: task42_discovery.inspect_supplement(
            "Q1", {"method": "GET", "url": page, "reviewConclusion": "none"}
        ),
    }[probe]()
    expected = FAILURES.get(failure, f"RuntimeError:response-exceeded-{cap}-byte-cap")
    assert result["retrievalError"] == expected
    if probe == "page":
        assert result["discoveryReason"] == f"retrieval-failed:{expected}"


@pytest.mark.parametrize("failure,expected", [
    ("connect", "ConnectionError: request failed"),
    ("oversized", "ValueError: access evidence exceeds 5MB cap"),
])
def test_access_review_errors_omit_exception_text(monkeypatch, tmp_path, failure, expected):
    monkeypatch.setattr(requests, "get", fake_request(failure, b"x" * 5_000_001))
    rows = task41_review.collect_access(tmp_path)
    assert {row["error"] for row in rows} == {expected}


def fixture(key):
    source = fps.load_first_party_sources()[key]
    return source, json.loads((FIXTURES / f"{key}.json").read_text(encoding="utf-8"))


def unapproved_posting_host():
    source = fps.load_first_party_sources()[SOURCE_KEY]
    fps._base_record(
        source, source_id="1", url=ADDRESS, title="Job", description="",
        location=None, date_posted=None,
    )


def invalid_workday_path():
    source, payload = fixture("first-party-accenture")
    payload = deepcopy(payload)
    payload["listingPages"][0]["jobPostings"][0]["externalPath"] = f"/{MARKER}"
    fps.records_from_payload(payload, source)


def invalid_selectminds_link():
    source = fps.load_first_party_sources()[SELECTMINDS_KEY]
    fps._SelectMindsListingParser(source, "1").feed(f'<a class="job_link" href="{ADDRESS}">')


def invalid_selectminds_detail():
    source, payload = fixture(SELECTMINDS_KEY)
    detail = payload["details"][0]
    changed = detail["html"].replace("School of Medicine, Stanford", MARKER)
    assert changed != detail["html"]
    detail["html"] = changed
    fps.records_from_payload(payload, source)


def invalid_microsoft_permalink():
    source, payload = fixture("first-party-microsoft-research")
    payload["listingPages"][0]["posts"][0]["permalink"] = ADDRESS
    fps.records_from_payload(payload, source)


def unapproved_detail_host():
    source = fps.load_first_party_sources()[SOURCE_KEY]
    fps._fetch_body_from_hosts(source, ADDRESS, {source.allowed_host})


@pytest.mark.parametrize("trigger,message", [
    (unapproved_posting_host, "unapproved host"),
    (invalid_workday_path, "invalid or duplicate job path"),
    (invalid_selectminds_link, "invalid job URL"),
    (invalid_selectminds_detail, "exact Medicine contract"),
    (invalid_microsoft_permalink, "permalink/content contract"),
    (unapproved_detail_host, "escaped its reviewed hosts"),
])
def test_employer_source_messages_omit_source_values(trigger, message):
    with pytest.raises(fps.FirstPartySourceError, match=message) as caught:
        trigger()
    assert_clean(str(caught.value))
    # Values read from the response, such as job IDs, are quoted with repr().
    assert "'" not in str(caught.value)


@pytest.mark.parametrize("check", [
    lambda graph: live_records.validate_graph(graph, ROOT),
    first_party_pilot.validate_pilot_graph,
])
def test_rdf_validation_errors_name_constraints_not_values(check):
    graph = Graph()
    job = URIRef(ADDRESS)
    graph.add((job, RDF.type, live_records.SCHEMA.JobPosting))
    graph.add((job, live_records.SCHEMA.title, Literal(MARKER)))
    with pytest.raises(RuntimeError, match="failed SHACL.*url MinCount x1") as caught:
        check(graph)
    assert_clean(str(caught.value))


def test_rdf_validation_errors_keep_only_messages_and_paths_from_our_shapes():
    shapes = Graph().parse(format="turtle", data="""
        @prefix sh: <http://www.w3.org/ns/shacl#> .
        @prefix ex: <https://shapes.example/> .
        ex:Shape a sh:NodeShape ; sh:targetSubjectsOf ex:name ;
          sh:sparql [ sh:message "Our fixed message." ;
            sh:select "SELECT $this ?path WHERE { $this ?path ?value }" ] ;
          sh:sparql [ sh:message "Quotes {?value}" ;
            sh:select "SELECT $this ?value WHERE { $this <https://shapes.example/name> ?value }" ] .
    """)
    data = Graph()
    data.add((URIRef(ADDRESS), URIRef("https://shapes.example/name"), Literal(MARKER)))
    data.add((URIRef(ADDRESS), URIRef(f"https://shapes.example/{MARKER}"), Literal(1)))
    _, results, _ = pyshacl.validate(data, shacl_graph=shapes)
    assert rdf_utils.shacl_failures(results, shapes) == "SPARQL x1; SPARQL (Our fixed message.) x2"


def test_promotion_log_names_only_the_type_of_system_errors(monkeypatch, capsys):
    def promote(*_args):
        raise OSError(28, "cannot write", ADDRESS)

    monkeypatch.setattr(promote_jobs_snapshot, "promote", promote)
    with pytest.raises(SystemExit) as caught:
        promote_jobs_snapshot.main(["--runtime", "runtime", "--destination", "jobs"])
    assert caught.value.code == 1
    logged = capsys.readouterr().err
    assert "promotion failed: OSError ENOSPC" in logged
    assert_clean(logged)
