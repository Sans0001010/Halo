"""No network or personal credentials. Model discovery and Responses contracts."""
from pathlib import Path
import json
import tempfile
import unittest
from unittest.mock import MagicMock, patch

import gpt_catalog
import gpt_text
import halo_core
from gpt_budget import Budget


class CatalogTests(unittest.TestCase):
    def setUp(self):
        self.folder=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.b=Budget(self.folder)
        self.b.save_key("sk-fake")
        self.b.use_provider()
        self.enterContext(patch("socket.getaddrinfo",side_effect=AssertionError("offline")))
        self.http=self.enterContext(patch("gpt_catalog.http.client.HTTPSConnection"))
        self.response=MagicMock(status=200)
        self.http.return_value.getresponse.return_value.__enter__.return_value=self.response
        self.ids=["gpt-6.2-sol","gpt-realtime-2","tts-1","unknown-new-model"]
        self.response.read.return_value=json.dumps(dict(object="list",data=[dict(id=i) for i in self.ids])).encode()

    def test_only_model_ids_are_saved_and_selectable_in_scope(self):
        self.b.refresh_catalog(lambda:True)
        self.assertEqual(self.http.call_args.args,("api.openai.com",))
        self.assertEqual(self.http.return_value.request.call_args.args,("GET","/v1/models"))
        stored=Budget(self.folder).catalog()
        self.assertEqual(set(stored),{"ids","updated"})
        self.assertEqual(stored["ids"],sorted(self.ids))
        catalog=gpt_catalog.visible(halo_core.models(),stored)
        self.assertEqual([r["id"] for r in catalog["text"]],["gpt-6.2-sol"])
        self.assertEqual([r["id"] for r in catalog["voice"]],["gpt-realtime-2"])
        self.assertEqual(catalog["other"],["tts-1","unknown-new-model"])
        self.b.select_model("text","gpt-6.2-sol",180000)
        self.assertEqual(self.b.view()["spent"],0)
        for model in (gpt_text.MODEL,"tts-1","unknown-new-model"):
            with self.assertRaises(ValueError):
                self.b.select_model("text",model,30000)
        self.b.save_key("sk-other")
        self.assertEqual(self.b.catalog(),{})

    def test_failed_or_cancelled_refresh_retains_previous_list(self):
        old=self.b.refresh_catalog(lambda:True)
        for status in (302,401,403,500):
            self.response.status=status
            with self.assertRaises(ValueError):
                self.b.refresh_catalog(lambda:True)
        self.response.status=200
        self.response.read.return_value=b'{"object":"list","data":[{"id":"broken id"}]}'
        with self.assertRaises(ValueError):
            self.b.refresh_catalog(lambda:True)
        with self.assertRaises(ValueError):
            self.b.refresh_catalog(lambda:False)
        self.assertEqual(self.b.catalog(),old)
        self.assertEqual(self.http.call_count,6)

    def test_project_change_cannot_copy_catalog(self):
        def swap(*args):
            self.b.save_key("sk-other")
            return b'{"object":"list","data":[{"id":"gpt-6.2-sol"}]}'
        self.response.read.side_effect=swap
        with self.assertRaises(ValueError):
            self.b.refresh_catalog(lambda:True)
        self.assertFalse(self.b.catalog())

    def test_compatible_parameters_and_cached_input_receipt(self):
        for item in halo_core.models()["text"]:
            body=gpt_text.configure(gpt_text.payload("在吗",[]),item["id"])
            self.assertEqual(body["model"],item["id"])
            if item["id"].startswith("gpt-6"):
                self.assertEqual(body["reasoning"],{"effort":"low"})
            if item["id"].startswith("gpt-4"):
                self.assertNotIn("reasoning",body)
        details=dict(cached_tokens=500,cache_write_tokens=1000,
                     cache_write_tokens_details=dict(ttl_30m_tokens=1000,ttl_12h_tokens=0))
        result=dict(model="gpt-6.2-sol",status="completed",service_tier="default",max_output_tokens=4096,
                    usage=dict(input_tokens=2000,output_tokens=300,total_tokens=2300,input_tokens_details=details))
        self.assertEqual(gpt_text.receipt(result,"gpt-6.2-sol"),6550)
        with self.assertRaises(gpt_text.TextError):
            gpt_text.receipt(result,"gpt-6.1-sol")
        details["cache_write_tokens"]=1501
        with self.assertRaises(gpt_text.TextError):
            gpt_text.receipt(result,"gpt-6.2-sol")
