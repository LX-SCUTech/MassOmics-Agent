"""生物学解释检索增强：证据抽取、文献缓存、引用校验与离线复现。"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from web_frontend.backend.agent_c.bio_interpretation import (
    generate_bio_interpretation,
    merge_bio_section,
    validate_interpretation,
)
from web_frontend.backend.agent_c import bio_literature
from web_frontend.backend.agent_c.bio_literature import build_bio_evidence, rank_records
from web_frontend.backend.agent_c.bio_targets import build_bio_targets, pathway_category
from web_frontend.backend.agent_c.knowledge.build_kegg_tables import parse_pathway_brite

PLAN = {"objective": "对都匀毛尖数据进行非靶向代谢组学分析，比较 BK 与 DY，并给出通路解释。"}

EGCG_ABSTRACT = (
    "Epigallocatechin gallate is the most abundant catechin in green tea (Camellia sinensis). "
    "Its content differed among tea grades and contributed to astringency of the infusion."
)
THEOBROMINE_ABSTRACT = (
    "Theobromine and caffeine were quantified in six tea types. Theobromine fluctuated with the "
    "manufacturing process of tea while caffeine remained stable."
)


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def make_annotated_results(root: Path) -> None:
    stats = root / "mixOmics" / "结果"
    _write(stats / "differential_metabolites.csv",
           "Feature,log2FC,pvalue,padj,neglog10p,Significant,VIP,mz,rt\n"
           "FT0001,3.5,1e-6,1e-5,6,True,1.40,459.0921,300\n"
           "FT0002,-4.0,2e-5,1e-4,4.7,True,1.20,181.0717,120\n"
           "FT0003,2.0,1e-3,4e-3,3,True,1.10,300.1000,200\n"
           "FT0004,1.5,1e-2,3e-2,2,True,1.05,195.0877,90\n")
    _write(stats / "differential_summary.txt", "Differential metabolites: 4\nContrast: DY vs BK (QC excluded)\n")
    _write(stats / "vip_scores.csv", '"Feature","VIP"\n"FT0001",1.40\n"FT0002",1.20\n"FT0003",1.10\n"FT0004",1.05\n')
    _write(root / "spectral_annotation" / "结果" / "differential_feature_table_library_match_clean&add.csv",
           '"Feature","log2FC","VIP","mz","rt","compound_name","cosine_score","smiles","formula","inchikey","kegg_id"\n'
           '"FT0001",3.5,1.40,459.0921,300,"(-)-Epigallocatechin gallate",0.84,NA,"C22H18O11",NA,"C09731"\n'
           '"FT0002",-4.0,1.20,181.0717,120,"Theobromine",0.885,NA,"C7H8N4O2",NA,"C07480"\n'
           '"FT0003",2.0,1.10,300.1000,200,"1043854-13-2",0.78,NA,NA,NA,NA\n'
           '"FT0004",1.5,1.05,195.0877,90,NA,NA,NA,NA,NA,"C07481"\n')
    _write(root / "KEGG_compound_enrichment" / "结果" / "kegg_compound_enrich.csv",
           '"ID","Description","GeneRatio","BgRatio","pvalue","p.adjust","qvalue","geneID","Count"\n'
           '"map00232","map00232","2/4","10/6678",1e-4,0.002,0.001,"C07480/C07481",2\n'
           '"map05230","map05230","1/4","37/6678",1e-3,0.01,0.008,"C00025",1\n')


def make_no_identity_results(root: Path) -> None:
    stats = root / "mixOmics" / "结果"
    _write(stats / "vip_scores.csv", '"Feature","VIP"\n"FT0001",1.5\n"FT0002",1.4\n')
    _write(stats / "statistical_analysis_mixomics_summary.txt",
           "groups: DY-1 | DY-2\nn_samples: 6\nn_features: 2\nselected features: 2\n")
    _write(stats / "heatmap_top_vip_matrix.csv",
           '"","DY-1-1","DY-1-2","DY-1-3","DY-2-1","DY-2-2","DY-2-3"\n'
           '"FT0001",1,1,1,-1,-1,-1\n"FT0002",-1,-1,-1,1,1,1\n')
    _write(root / "agent_b_receipt.json", json.dumps({"stages": [
        {"stage": "statistical_analysis:4:mixOmics", "status": "failed"},
        {"stage": "differential_feature_extraction:5:extract_differential_features", "status": "skipped"},
    ]}))


def fake_fetcher(query: dict) -> tuple[list[dict], str]:
    records = [
        {"pmid": "111", "doi": "10.1/egcg", "title": "Catechins in green tea grades", "abstract": EGCG_ABSTRACT,
         "year": "2020", "journal": "Food Chem", "authors": "A B", "source": "fake"},
        {"pmid": "222", "doi": "", "title": "Alkaloids in tea processing", "abstract": THEOBROMINE_ABSTRACT,
         "year": "2019", "journal": "J Food Compos Anal", "authors": "C D", "source": "fake"},
        {"pmid": "333", "doi": "", "title": "Theobromine in cocoa", "year": "2015", "journal": "X",
         "abstract": "Theobromine is the main methylxanthine of cocoa products and chocolate.",
         "authors": "E F", "source": "fake"},
    ]
    return records, "fake"


def failing_fetcher(query: dict) -> tuple[list[dict], str]:
    raise AssertionError("offline mode must not fetch")


class FakeLLM:
    def __init__(self, payload: dict) -> None:
        self.payload = payload
        self.calls = 0

    def think_complete(self, messages, temperature=0.1, max_tokens=4096):
        self.calls += 1
        return json.dumps(self.payload, ensure_ascii=False)


class BioTargetsTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_annotated_targets(self) -> None:
        results = self.root / "annotated"
        make_annotated_results(results)
        targets = build_bio_targets(results)
        self.assertEqual(targets["identity_status"], "annotated")
        names = {e["name"] for e in targets["entities"] if e["kind"] == "compound"}
        self.assertIn("(-)-Epigallocatechin gallate", names)
        self.assertIn("Theobromine", names)
        self.assertNotIn("1043854-13-2", names, "CAS numbers are not literature queries")
        ann = {f["feature_id"]: f["annotation"] for f in targets["features"]}
        self.assertEqual(ann["FT0004"]["status"], "ms1_kegg_putative")
        self.assertFalse(ann["FT0004"]["searchable"])
        categories = {p["pathway_id"]: p["category"] for p in targets["pathways"]}
        self.assertEqual(categories["map00232"], "metabolism")
        self.assertEqual(categories["map05230"], "human_disease")
        self.assertTrue(any(e["kind"] == "pathway" and e["kegg_id"] == "map00232" for e in targets["entities"]))
        self.assertFalse(any(e["kind"] == "pathway" and e["kegg_id"] == "map05230" for e in targets["entities"]))
        egcg_fact = next(r for r in targets["result_facts"] if r.get("feature_id") == "FT0001")
        self.assertIn("DY vs BK", egcg_fact["text"])
        self.assertIn("未核验", egcg_fact["text"])

    def test_no_identity_gap(self) -> None:
        results = self.root / "ft_only"
        make_no_identity_results(results)
        targets = build_bio_targets(results)
        self.assertEqual(targets["identity_status"], "no_identity")
        self.assertEqual(targets["entities"], [])
        self.assertIn("MS2 谱库匹配（化合物身份）", targets["identity_gap"]["missing_analyses"])
        kinds = [r["kind"] for r in targets["result_facts"]]
        self.assertIn("pattern", kinds)
        self.assertIn("identity_gap", kinds)

    def test_pathway_category(self) -> None:
        self.assertEqual(pathway_category("map00970"), "genetic_information")
        self.assertEqual(pathway_category("map01230"), "global_map")
        self.assertEqual(pathway_category("map04974"), "organismal_or_cellular")
        self.assertEqual(pathway_category("map00941"), "metabolism")

    def test_brite_classes_match_kegg_sections(self) -> None:
        keg = """
A<b>Metabolism</b>
B  Global and overview maps
C    01230 Biosynthesis of amino acids
B  Biosynthesis of other secondary metabolites
C    00941 Flavonoid biosynthesis
A<b>Genetic Information Processing</b>
B  Translation
C    00970 Aminoacyl-tRNA biosynthesis
A<b>Environmental Information Processing</b>
B  Signal transduction
C    04152 AMPK signaling pathway
A<b>Cellular Processes</b>
B  Transport and catabolism
C    04140 Autophagy - animal
A<b>Organismal Systems</b>
B  Digestive system
C    04974 Protein digestion and absorption
A<b>Human Diseases</b>
B  Cancer: overview
C    05230 Central carbon metabolism in cancer
A<b>Drug Development</b>
B  Chronology
C    07011 Penicillins
"""
        got = {map_id: category for map_id, category, _section in parse_pathway_brite(keg)}
        self.assertEqual(got["map01230"], "global_map")
        self.assertEqual(got["map00941"], "metabolism")
        self.assertEqual(got["map00970"], "genetic_information")
        self.assertEqual(got["map04152"], "environmental_information")
        self.assertEqual(got["map04140"], "cellular_processes")
        self.assertEqual(got["map04974"], "organismal_or_cellular")
        self.assertEqual(got["map05230"], "human_disease")
        self.assertEqual(got["map07011"], "drug")
        payload = {
            "name": "br08901",
            "children": [{
                "name": "Metabolism",
                "children": [{
                    "name": "Global and overview maps",
                    "children": [{"name": "01230 Biosynthesis of amino acids"}],
                }],
            }],
        }
        self.assertEqual(parse_pathway_brite(json.dumps(payload))[0][1], "global_map")


class BioEvidenceTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.results = self.root / "annotated"
        make_annotated_results(self.results)
        self.out = self.root / "out"

    def test_rank_requires_entity_and_matrix(self) -> None:
        query = {"entity_terms": ["Theobromine"], "matrix_terms": ["Camellia sinensis", "tea"], "extra_terms": []}
        kept = rank_records(query, fake_fetcher(query)[0])
        self.assertEqual([r["pmid"] for r in kept], ["222"], "cocoa abstract lacks the tea matrix")

    def test_online_then_offline_reproducible(self) -> None:
        online = build_bio_evidence(self.results, self.out, plan=PLAN, mode="online", fetcher=fake_fetcher)
        self.assertEqual([m["id"] for m in online["matrices"]], ["tea"])
        self.assertTrue(online["literature"])
        self.assertTrue(any(c["card_id"] == "tea_catechins_taste_antioxidant" for c in online["cards"]))
        self.assertTrue(any(c["card_id"] == "ora_parameter_sensitivity" for c in online["cards"]))
        self.assertTrue(any(k["kegg_id"] == "C07480" for k in online["kegg"]))
        cache = list((self.out / "bio_evidence" / "queries").glob("*.json"))
        self.assertTrue(cache)
        offline = build_bio_evidence(self.results, self.out, plan=PLAN, mode="offline", fetcher=failing_fetcher)
        self.assertEqual(offline["fingerprint"], online["fingerprint"])
        self.assertEqual([lit["pmid"] for lit in offline["literature"]],
                         [lit["pmid"] for lit in online["literature"]])

    def test_pubmed_doi_ignores_reference_list(self) -> None:
        xml = b"""<PubmedArticleSet><PubmedArticle>
<MedlineCitation><PMID>42280672</PMID><Article>
<Journal><JournalIssue><PubDate><Year>2026</Year></PubDate></JournalIssue><ISOAbbreviation>Plants (Basel)</ISOAbbreviation></Journal>
<ArticleTitle>Fuliang tea flavor metabolites.</ArticleTitle>
<ELocationID EIdType="doi">10.3390/plants15010001</ELocationID>
<Abstract><AbstractText>Theanine in tea.</AbstractText></Abstract>
<AuthorList><Author><LastName>Yue</LastName><Initials>C</Initials></Author></AuthorList>
</Article></MedlineCitation>
<PubmedData><ReferenceList><Reference><Citation>Other paper</Citation>
<ArticleIdList><ArticleId IdType="doi">10.1093/plcell/koaf094</ArticleId></ArticleIdList></Reference></ReferenceList>
</PubmedData></PubmedArticle></PubmedArticleSet>"""
        replies = [json.dumps({"esearchresult": {"idlist": ["42280672"]}}).encode(), xml]
        with mock.patch.object(bio_literature, "_get", side_effect=lambda *a, **k: replies.pop(0)):
            records = bio_literature.search_pubmed("theanine tea")
        self.assertEqual(records[0]["doi"], "10.3390/plants15010001")
        self.assertEqual(records[0]["authors"], "Yue C")

    def test_benchmark_blind_keeps_generic_only(self) -> None:
        _write(self.results / "knowledge_policy.json", json.dumps({"analysis_context": "benchmark_blind"}))
        pack = build_bio_evidence(self.results, self.out, plan=PLAN, mode="online", fetcher=failing_fetcher)
        self.assertEqual(pack["mode"], "generic_only")
        self.assertEqual(pack["literature"], [])
        self.assertTrue(pack["cards"])
        self.assertTrue(all(not c["card_id"].startswith("tea_") for c in pack["cards"]))
        self.assertTrue(any(c["card_id"] == "ora_parameter_sensitivity" for c in pack["cards"]))
        self.assertTrue(any(c["card_id"] == "metabolite_identification_reporting" for c in pack["cards"]))


class BioInterpretationTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.results = self.root / "annotated"
        make_annotated_results(self.results)
        self.out = self.root / "out"
        self.pack = build_bio_evidence(self.results, self.out, plan=PLAN, mode="online", fetcher=fake_fetcher)
        self.egcg = next(e for e in self.pack["entities"] if "Epigallocatechin" in e["name"])
        self.r_egcg = self.egcg["result_refs"][0]
        self.c_catechin = next(c["id"] for c in self.pack["cards"]
                               if c["card_id"] == "tea_catechins_taste_antioxidant")
        self.l_egcg = next(lit["id"] for lit in self.pack["literature"] if lit["pmid"] == "111")

    def _llm_payload(self) -> dict:
        return {
            "summary": "差异特征中有注释为儿茶素类和生物碱的候选。",
            "findings": [
                {"statement": "注释为 Epigallocatechin gallate 的特征（谱库候选）在 DY 中较高，儿茶素与茶汤苦涩味相关。",
                 "type": "inference", "result_refs": [self.r_egcg],
                 "evidence_refs": [self.c_catechin, self.l_egcg], "entities": [self.egcg["entity_id"]]},
                {"statement": "该特征与文献 L99 一致。", "type": "inference",
                 "result_refs": [self.r_egcg], "evidence_refs": ["L99"], "entities": []},
                {"statement": "DY 中 quercetin 含量升高。", "type": "inference",
                 "result_refs": [self.r_egcg], "evidence_refs": [self.l_egcg], "entities": []},
                {"statement": "Epigallocatechin gallate 候选在 DY 中较高。", "type": "fact",
                 "result_refs": [], "evidence_refs": [self.l_egcg], "entities": []},
                {"statement": "Epigallocatechin gallate 候选可能与等级相关。", "type": "inference",
                 "result_refs": [self.r_egcg], "evidence_refs": [], "entities": []},
                {"statement": "加工导致了儿茶素代谢重塑。", "type": "inference",
                 "result_refs": [self.r_egcg], "evidence_refs": [self.c_catechin], "entities": []},
                {"statement": f"注释为 Epigallocatechin gallate 的特征与苦涩味相关（{self.c_catechin}）。",
                 "type": "inference", "result_refs": [self.r_egcg], "evidence_refs": [], "entities": []},
                {"statement": "注释为 Epigallocatechin gallate 的特征较高，符合文献报道。", "type": "fact",
                 "result_refs": [self.r_egcg], "evidence_refs": [self.l_egcg], "entities": []},
                {"statement": "注释为 Epigallocatechin gallate 的特征与涩味相关。", "type": "inference",
                 "result_refs": [self.r_egcg], "evidence_refs": [self.c_catechin],
                 "entities": ["(-)-Epigallocatechin gallate", "Unknown thing"]},
            ],
            "unresolved": ["FT0003 只有 CAS 编号，无法解释。"],
            "validation_suggestions": [{"text": "用标准品核对 EGCG。", "evidence_refs": [self.c_catechin]}],
        }

    def test_validation_rules(self) -> None:
        interp = validate_interpretation(self._llm_payload(), self.pack)
        reasons = [c["reason"] for c in interp["corrections"]]
        self.assertIn("unknown_ref", reasons)
        self.assertIn("unsupported_compound", reasons)
        self.assertIn("fact_without_result_ref", reasons)
        self.assertIn("inference_without_evidence", reasons)
        statements = [f["statement"] for f in interp["findings"]]
        self.assertFalse(any("L99" in s for s in statements))
        self.assertFalse(any("quercetin" in s for s in statements))
        types = {f["statement"]: f["type"] for f in interp["findings"]}
        self.assertEqual(types["Epigallocatechin gallate 候选在 DY 中较高。"], "inference")
        self.assertEqual(types["Epigallocatechin gallate 候选可能与等级相关。"], "hypothesis")
        self.assertEqual(types["加工导致了儿茶素代谢重塑。"], "hypothesis")
        inline = f"注释为 Epigallocatechin gallate 的特征与苦涩味相关（{self.c_catechin}）。"
        self.assertEqual(types[inline], "inference")
        self.assertEqual(types["注释为 Epigallocatechin gallate 的特征较高，符合文献报道。"], "inference")
        self.assertIn("fact_with_external_evidence", reasons)
        by_name = next(f for f in interp["findings"] if f["statement"] == "注释为 Epigallocatechin gallate 的特征与涩味相关。")
        self.assertEqual(by_name["entities"], [self.egcg["entity_id"]])
        self.assertIn("entity_unmapped", reasons)

    def test_generate_and_offline_reuse(self) -> None:
        llm = FakeLLM(self._llm_payload())
        first = generate_bio_interpretation(self.pack, self.out, llm_client=llm)
        self.assertEqual(first["source"], "llm")
        md = first["markdown"]
        self.assertIn("## 生物学解释（检索增强）", md)
        self.assertIn("### 参考文献", md)
        self.assertIn("PMID:111", md)
        merged = merge_bio_section("# R\n\n## 科学解读\n\nx\n", md)
        self.assertLess(merged.index("## 生物学解释"), merged.index("## 科学解读"))
        offline_pack = build_bio_evidence(self.results, self.out, plan=PLAN, mode="offline", fetcher=failing_fetcher)
        second = generate_bio_interpretation(offline_pack, self.out, llm_client=llm)
        self.assertEqual(second["source"], "cached")
        self.assertEqual(second["markdown"], md)
        self.assertEqual(llm.calls, 1)

    def test_fallback_without_llm(self) -> None:
        result = generate_bio_interpretation(self.pack, self.out, use_llm=False)
        self.assertEqual(result["source"], "fallback")
        self.assertTrue(any(self.c_catechin in f["evidence_refs"] for f in result["findings"]))


class NoIdentityInterpretationTest(unittest.TestCase):
    def test_compound_claims_dropped(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            results = Path(tmp) / "ft_only"
            make_no_identity_results(results)
            out = Path(tmp) / "out"
            pack = build_bio_evidence(results, out, plan=PLAN, mode="online", fetcher=fake_fetcher)
            self.assertEqual(pack["identity_status"], "no_identity")
            self.assertTrue(all(c["role"] == "matrix_context" for c in pack["cards"]))
            cards = {c["card_id"]: c["id"] for c in pack["cards"]}
            context_card = cards["tea_catechins_taste_antioxidant"]
            theanine_card = cards["tea_theanine_umami"]
            process_card = cards["tea_processing_amino_catechin_alkaloid"]
            pattern = next(r["id"] for r in pack["result_facts"] if r["kind"] == "pattern")
            context_claim = "DY-2 组的特征偏离可能对应不同加工阶段。"
            llm = FakeLLM({
                "summary": "",
                "findings": [
                    {"statement": "高 VIP 特征在 DY-1 与 DY-2 之间各有分布。", "type": "fact",
                     "result_refs": [pattern], "evidence_refs": [], "entities": []},
                    {"statement": "这些特征可能是儿茶素，提示苦涩味差异。", "type": "hypothesis",
                     "result_refs": [pattern], "evidence_refs": [context_card], "entities": []},
                    {"statement": context_claim, "type": "inference",
                     "result_refs": [pattern], "evidence_refs": [process_card], "entities": []},
                ],
                "unresolved": [],
                "validation_suggestions": [
                    {"text": f"补做 MS2 谱库匹配后，靶向核对儿茶素与茶氨酸（{context_card}, {theanine_card}）。",
                     "evidence_refs": []},
                    {"text": "可检测咖啡碱。", "evidence_refs": [theanine_card]},
                ],
            })
            result = generate_bio_interpretation(pack, out, llm_client=llm)
            types = {f["statement"]: f["type"] for f in result["findings"]}
            self.assertEqual(types, {"高 VIP 特征在 DY-1 与 DY-2 之间各有分布。": "fact",
                                     context_claim: "hypothesis"})
            reasons = [c["reason"] for c in result["corrections"]]
            self.assertIn("compound_claim_without_identity", reasons)
            self.assertIn("context_only_evidence", reasons)
            self.assertIn("需要补做", result["markdown"])
            self.assertEqual(len(result["validation_suggestions"]), 1)
            fact = next(f for f in result["findings"] if f["type"] == "fact")
            self.assertEqual(fact["basis"], "本次结果")

    def test_identifier_query_terms_and_background_claim(self) -> None:
        from web_frontend.backend.agent_c.bio_literature import _phrase_terms

        terms = _phrase_terms({
            "name": "theanine",
            "kegg_id": "C01047",
            "inchikey": "DATAGRASWZHBAO-UHFFFAOYSA-N",
            "synonyms": [],
        })
        self.assertIn("C01047", terms)
        self.assertIn("DATAGRASWZHBAO-UHFFFAOYSA-N", terms)
        checked = validate_interpretation(
            {
                "summary": "",
                "findings": [{
                    "statement": "本次分析检出显著变化。",
                    "type": "inference",
                    "result_refs": [],
                    "evidence_refs": [],
                    "entities": [],
                }],
                "unresolved": [],
                "validation_suggestions": [],
            },
            {
                "identity_status": "annotated",
                "result_facts": [],
                "entities": [],
                "cards": [],
                "kegg": [],
                "literature": [],
                "features": [],
            },
        )
        self.assertEqual(checked["findings"], [])
        self.assertIn("background_stated_as_result", [c["reason"] for c in checked["corrections"]])
        from web_frontend.backend.agent_c.bio_interpretation import build_evidence_matrix

        matrix = build_evidence_matrix({
            "identity_status": "no_identity",
            "cards": [{
                "id": "C1",
                "role": "matrix_context",
                "statement": "茶氨酸常见于茶叶。",
                "refs": [{"title": "Tea paper", "doi": "10.1/tea", "pmid": "1"}],
            }],
            "literature": [],
            "entities": [],
        })
        self.assertEqual(matrix[0]["evidence_type"], "background")
        self.assertEqual(matrix[0]["related_feature"], "")
        self.assertEqual(matrix[0]["relevance"], "low")


if __name__ == "__main__":
    unittest.main()
