"""Offline tests for the GUI's curated research boundary."""

import json
import unittest
from urllib.error import HTTPError
from unittest.mock import patch

import panda_research as research


def article(**overrides):
    return {
        "source": "MED", "pmid": "123", "title": "A study of stress",
        "pubTypeList": {"pubType": ["Journal Article"]},
        "journalInfo": {"journal": {"title": "Example Journal"}},
        "abstractText": "<h4>Results</h4>Example findings.",
        **overrides,
    }


class ResearchTests(unittest.TestCase):
    def test_search_filters_sources_and_uses_only_fixed_endpoints(self):
        journals = json.dumps({"resultList": {"result": [
            article(),
            article(source="PPR"),
            article(pubTypeList={"pubType": ["Journal Article", "Retracted Publication"]}),
        ]}})
        education = b"""<nlmSearchResult><list>
          <document url="https://medlineplus.gov/stress.html">
            <content name="title">&lt;b&gt;Stress&lt;/b&gt;</content>
            <content name="FullSummary">Educational text.</content>
          </document>
          <document url="https://medlineplus.gov.other.example/stress.html">
            <content name="title">Other source</content>
            <content name="FullSummary">Should not appear.</content>
          </document>
        </list></nlmSearchResult>"""
        with patch.object(research, "_read", side_effect=[journals, education]) as read:
            sources, errors = research.search_concept("  stress  ")
        self.assertEqual(errors, [])
        self.assertEqual([source["url"] for source in sources], [
            "https://pubmed.ncbi.nlm.nih.gov/123/",
            "https://medlineplus.gov/stress.html",
        ])
        self.assertEqual(sources[0]["excerpt"], "Results Example findings.")
        self.assertEqual(sources[1]["title"], "Stress")
        self.assertEqual([c.args[0] for c in read.call_args_list], [
            research.JOURNAL_SEARCH, research.EDUCATION_SEARCH,
        ])
        self.assertIn('SRC:MED AND PUB_TYPE:"journal article"', read.call_args_list[0].args[1]["query"])
        self.assertEqual(read.call_args_list[1].args[1]["term"], '"stress"')

    def test_invalid_concept_never_goes_to_a_provider(self):
        with patch.object(research, "_read") as read:
            for value in ("", "https://example.com", "a@b.test", 'stress" OR *', "x" * 121):
                with self.subTest(value=value), self.assertRaises(ValueError):
                    research.search_concept(value)
        read.assert_not_called()

    def test_one_provider_failure_does_not_hide_the_other(self):
        journals = json.dumps({"resultList": {"result": [article()]}})
        redirect = HTTPError(research.EDUCATION_SEARCH, 302, "Found", None, None)
        with patch.object(research, "_read", side_effect=[journals, redirect]):
            sources, unavailable = research.search_concept("stress")
        self.assertEqual(unavailable, ["MedlinePlus"])
        self.assertIn("https://pubmed.ncbi.nlm.nih.gov/123/", research.reference_list(sources))

    def test_payload_limits_and_no_redirects(self):
        with patch.object(research, "build_opener") as build:
            response = build.return_value.open.return_value.__enter__.return_value
            response.read.return_value = b"x" * (research._MAX_RESPONSE + 1)
            with self.assertRaises(ValueError):
                research._read(research.JOURNAL_SEARCH, {"query": "test"})
            redirect_handler = build.call_args.args[0]
        self.assertIsNone(redirect_handler.redirect_request(None, None, 302, "", {}, "https://example.com"))
        with patch.object(research, "_read", return_value=b'<!DOCTYPE bad><nlmSearchResult/>'):
            with self.assertRaises(ValueError):
                research._education("stress")


if __name__ == "__main__":
    unittest.main()
