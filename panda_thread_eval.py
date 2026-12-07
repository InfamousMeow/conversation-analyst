"""Evaluate thread reconstruction offline against synthetic, human-authored labels."""

from collections import Counter
from datetime import datetime
import json
from math import comb
from pathlib import Path

from panda_threads import reconstruct


def adjusted_rand(expected, predicted):
    if len(expected) != len(predicted):
        raise ValueError("ARI needs labels for the same utterances.")
    if len(expected) < 2:
        return 1.0
    pairs = comb(len(expected), 2)
    joint = sum(comb(count, 2) for count in Counter(zip(expected, predicted)).values())
    left = sum(comb(count, 2) for count in Counter(expected).values())
    right = sum(comb(count, 2) for count in Counter(predicted).values())
    doubled_baseline = 2 * left * right
    scaled_maximum = pairs * (left + right)
    if scaled_maximum == doubled_baseline:
        return 1.0
    return (2 * joint * pairs - doubled_baseline) / (scaled_maximum - doubled_baseline)


def prf(correct, predicted, expected):
    precision = correct / predicted if predicted else 0.0
    recall = correct / expected if expected else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return precision, recall, f1


def evaluate(cases):
    correct = predicted_count = expected_count = found = 0
    gold_replies = predicted_replies = correct_replies = 0
    ari = {}
    for case in cases:
        gold = {}
        for row_index, row in enumerate(case["rows"], 1):
            offset = 0
            for sentence, (quote, parent) in enumerate(zip(row["sentences"], row["parents"], strict=True), 1):
                start = row["text"].index(quote, offset)
                offset = start + len(quote)
                gold[(row_index, start, offset)] = (f"M{row_index}.S{sentence}", parent)
        roots = {}
        for node, parent in gold.values():
            if node != parent and parent not in roots:
                raise ValueError("Annotation parent must be an earlier label or a self-link.")
            roots[node] = node if node == parent else roots[parent]
        graph = reconstruct(case["id"], case["rows"], datetime.fromisoformat)
        span_to_node = {(node.message_index, node.start, node.end): node.id for node in graph.utterances}
        predicted_links = {link.utterance_id: link for link in graph.links}
        predicted_to_gold = {span_to_node[span]: gold[span][0] for span in gold.keys() & span_to_node.keys()}
        expected_count += len(gold)
        predicted_count += len(span_to_node)
        found += len(predicted_to_gold)
        predicted_replies += sum(node != edge.parent.parent_id for node, edge in predicted_links.items())
        gold_replies += sum(node != target for node, target in gold.values())
        for span, (node, target) in gold.items():
            if span in span_to_node:
                edge = predicted_links[span_to_node[span]]
                if predicted_to_gold.get(edge.parent.parent_id) == target:
                    correct += 1
                    correct_replies += node != target

        # Score cluster recovery for all gold nodes. An unmatched sentence is a
        # distinct singleton, so segmentation failures cannot silently vanish.
        expected, actual = [], []
        for span, (utterance, _) in gold.items():
            expected.append(roots[utterance])
            actual.append(("predicted", predicted_links[span_to_node[span]].thread_id) if span in span_to_node
                          else ("unmatched", utterance))
        ari[case["id"]] = adjusted_rand(expected, actual)

    precision, recall, f1 = prf(found, predicted_count, expected_count)
    reply_precision, reply_recall, reply_f1 = prf(correct_replies, predicted_replies, gold_replies)
    return {"cases": len(cases), "annotated_sentences": expected_count,
            "segmentation_precision": precision, "segmentation_recall": recall, "segmentation_f1": f1,
            "parent_accuracy": correct / expected_count if expected_count else 0.0,
            "reply_precision": reply_precision, "reply_recall": reply_recall, "reply_f1": reply_f1,
            "thread_ari_by_case": ari, "mean_thread_ari": sum(ari.values()) / len(ari) if ari else None}


def cli():
    data = json.loads(Path(__file__).with_name("fixtures").joinpath("thread_annotations.json").read_text(encoding="utf-8"))
    if data["schema_version"] != 1:
        raise ValueError("Unsupported evaluation fixture version.")
    print(json.dumps(evaluate(data["cases"]), indent=2))


if __name__ == "__main__":
    cli()
