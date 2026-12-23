"""Deterministic RDF serialization helpers."""

import re
from collections import Counter
from pathlib import Path

from rdflib import BNode, Graph
from rdflib.compare import to_canonical_graph
from rdflib.namespace import SH


def write_deterministic_turtle(graph: Graph, destination: Path) -> None:
    """Write deterministic Turtle without needlessly canonicalizing named graphs.

    Live jobs graphs use stable IRIs for their internal resources.  RDFLib's
    blank-node canonicalizer becomes prohibitively expensive when thousands
    of structurally similar blank nodes are present, so only use it for
    legacy/input graphs that still contain blank nodes.
    """

    stable = Graph()
    for prefix, namespace in graph.namespace_manager.namespaces():
        stable.bind(prefix, namespace, replace=True)
    has_blank_nodes = any(
        isinstance(term, BNode)
        for triple in graph
        for term in triple
    )
    triples = to_canonical_graph(graph) if has_blank_nodes else graph
    for triple in triples:
        stable.add(triple)
    stable.serialize(destination=str(destination), format="turtle")


def shacl_failures(results: Graph, shapes: Graph) -> str:
    """Count SHACL failures by property and constraint, without record values.

    Paths and messages are kept only if our shapes define them, because a report
    can also take both from the data.
    """
    paths = set(shapes.objects(None, SH.path))
    messages = {str(message) for message in shapes.objects(None, SH.message)}
    counts = Counter()
    for result in results.objects(None, SH.result):
        path = results.value(result, SH.resultPath)
        component = str(results.value(result, SH.sourceConstraintComponent))
        label = re.split("[#/]", component)[-1].removesuffix("ConstraintComponent")
        if path in paths and not isinstance(path, BNode):
            label = f"{re.split('[#/]', path)[-1]} {label}"
        for message in sorted(map(str, results.objects(result, SH.resultMessage))):
            if message in messages:
                label += f" ({message})"
        counts[label] += 1
    return "; ".join(f"{label} x{count}" for label, count in sorted(counts.items()))
