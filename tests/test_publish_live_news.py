from __future__ import annotations

import pickle
import unittest
from unittest.mock import patch
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from scripts.publish_live_news import MIN_SECTION, TARGET, normalized_identity, parse_entry_time, select_sections
from scripts.dedupe_home_brief_stories import same_topic
from scripts import publish_live_news_filtered as filtered_news
from scripts import enforce_homepage_max_age as public_freshness
from scripts import publish_source_expansion_v3 as source_v3
from scripts.publish_source_expansion_v3 import homepage_ranked_select


class LiveNewsPublisherTests(unittest.TestCase):
    def test_expired_science_stories_do_not_occupy_the_ranked_slots(self) -> None:
        # Regression: formerly the top 15 expired science cards were selected,
        # then all were removed by the final guard despite six fresh alternatives.
        now = datetime(2026, 10, 12, 17, 0, tzinfo=timezone.utc)

        def story(index: int, category: str = "nauka") -> dict[str, str]:
            return {
                "title": f"Scientific discovery number {index}",
                "summary": f"Verified scientific result number {index}",
                "source": "Science Desk",
                "image": f"https://example.org/image-{index}.jpg",
                "link": f"https://example.org/science/{index}",
                "published_at": now.isoformat(),
                "category": category,
            }

        expired = [story(index) for index in range(15)]
        fresh = [story(index) for index in range(15, 21)]
        without_image = dict(story(21))
        without_image["image"] = ""
        exposure = {
            normalized_identity(item): {
                "first_seen_at": (now - timedelta(hours=25)).isoformat(),
                "source": item["source"],
                "title": item["title"],
            }
            for item in expired
        }
        exposure_before = {key: dict(value) for key, value in exposure.items()}
        previous = {"sections": {"nauka": expired}}
        config = [
            ("polityka", "Politics", []),
            ("nauka", "Science", []),
        ]

        def select_ranked(config, candidate_map, previous_map, selection_time):
            self.assertEqual(selection_time, now)
            self.assertEqual(previous_map["sections"]["nauka"], [])
            self.assertEqual(len(candidate_map["nauka"]), 6)
            return (
                {section_id: list(candidate_map.get(section_id, []))[:15]
                 for section_id, _, _ in config},
                {section_id: {} for section_id, _, _ in config},
            )

        with (
            patch.object(public_freshness, "_load_state", return_value={
                "schema_version": public_freshness.EXPOSURE_SCHEMA_VERSION,
                "languages": {"pl": exposure},
            }),
            patch.object(source_v3, "deduplicate_dispatches",
                         side_effect=lambda rows: (rows, {})),
            patch.object(source_v3, "cluster_events",
                         side_effect=lambda rows: (rows, {})),
            patch.object(source_v3, "_original_select_sections",
                         side_effect=select_ranked),
        ):
            selected, health = source_v3.select_sections(
                config,
                {"polityka": [], "nauka": expired + fresh + [without_image]},
                previous,
                now,
            )

        self.assertEqual([item["link"] for item in selected["nauka"]],
                         [item["link"] for item in fresh])
        self.assertEqual(health["nauka"]["public_exposure_preselection_rejected"], 16)
        self.assertEqual(health["nauka"]["public_exposure_preselection_version"],
                         public_freshness.POLICY_VERSION)
        # The early check must never start the clock for reserve candidates.
        self.assertEqual(exposure, exposure_before)

        # The final guard must agree with the early check, not discard six
        # candidates the selector just admitted.
        payload = {
            "sections": {"nauka": expired + fresh + [without_image]},
            "home": [],
            "home_reserve": [],
            "health": {},
        }
        guarded, _ = public_freshness.enforce_payload(
            payload, {key: dict(value) for key, value in exposure.items()}, now, "pl",
        )
        self.assertEqual([item["link"] for item in guarded["sections"]["nauka"]],
                         [item["link"] for item in fresh])

    def test_science_shortfall_does_not_republish_expired_articles(self) -> None:
        now = datetime(2026, 10, 12, 17, 0, tzinfo=timezone.utc)
        previous = {
            "title": "Old verified result",
            "source": "Science Desk",
            "link": "https://example.org/old-science",
            "image": "https://example.org/old.jpg",
            "published_at": now.isoformat(),
        }
        first_seen = (now - timedelta(hours=25)).isoformat()
        state = {normalized_identity(previous): {"first_seen_at": first_seen}}
        checked, reason = public_freshness.public_news_preselection_check(
            previous, state, now, "pl",
        )
        self.assertIsNone(checked)
        self.assertEqual(reason, "expired")
        self.assertEqual(state[normalized_identity(previous)]["first_seen_at"], first_seen)

    def test_tv_program_promotions_are_removed_from_all_source_pools(self) -> None:
        examples = [
            ("Polsat News", '"Śniadanie Rymanowskiego" w Polsat News i Interii', "polityka"),
            ("TVP Sport", "Sportowy wieczór (10.10.2026)", "sport"),
            ("CNN", "CNN Tonight: today's episode and guest lineup", "world-news"),
            ("TVN24", "Wydanie programu telewizyjnego. Oglądaj o 20:00", "polityka"),
        ]
        for source, title, section_id in examples:
            with self.subTest(source=source):
                candidate = {
                    "title": title,
                    "summary": "Zapraszamy do programu. Goście w studiu.",
                    "source": source,
                    "image": "https://example.com/image.jpg",
                    "link": "https://example.com/news/show",
                    "published_at": "2026-10-11T08:00:00+00:00",
                }
                self.assertEqual(
                    filtered_news._filter_stories([candidate], f"fresh/{section_id}/{source}"),
                    [],
                )
                self.assertEqual(
                    filtered_news._filter_stories([candidate], f"carried/pl/{section_id}"),
                    [],
                )
        report = {
            "title": "Rząd przyjął ustawę podatkową — podała stacja Polsat News",
            "summary": "Nowe przepisy weszły w życie.",
            "source": "Polsat News",
        }
        self.assertEqual(filtered_news._filter_stories([report], "fresh/polityka"), [report])

    def test_missing_war_story_is_degraded_not_a_publication_block(self) -> None:
        now = datetime(2026, 10, 17, 12, 0, tzinfo=timezone.utc)
        payload = {
            "sections": {"polityka": []},
            "home": [],
            "health": {"status": "ok", "sections": {}},
        }
        with patch.object(source_v3, "_original_build_language", return_value=payload):
            result = source_v3.build_language("pl", [], "test-marker", now)
        self.assertEqual(result["health"]["pl_ukraine_russia_war"]["status"], "missing")
        self.assertEqual(result["health"]["status"], "degraded")
        self.assertIn(
            "pl_homepage_ukraine_war_coverage_underfilled",
            result["health"]["editorial_warnings"],
        )

    def test_pl_politics_pool_includes_dedicated_rmf_world_feed(self) -> None:
        by_section = {
            section_id: feeds
            for section_id, _, feeds in source_v3.base.PL
        }
        self.assertIn(
            ("RMF24", "https://www.rmf24.pl/fakty/swiat/feed"),
            by_section["polityka"],
        )

    def test_pl_war_detector_rejects_incidental_political_war_reference(self) -> None:
        incidental = {
            "title": "Polityk: Ukraina chciała wciągnięcia Polski do wojny",
            "summary": "Wypowiedź dotyczy relacji polsko-ukraińskich i oceny działań władz w Kijowie.",
            "link": "https://example.com/incidental-war-reference",
        }
        occupied_territory = {
            "title": "Rosja przeprowadziła głosowanie na okupowanych terenach Ukrainy",
            "summary": "Materiał dotyczy okupowanych przez Rosję terytoriów Ukrainy.",
            "link": "https://example.com/occupied-ukraine",
        }
        self.assertFalse(
            filtered_news.is_pl_ukraine_russia_war_story(incidental)
        )
        self.assertTrue(
            filtered_news.is_pl_ukraine_russia_war_story(occupied_territory)
        )

    def test_pl_politics_selector_reserves_ukraine_war_story(self) -> None:
        now = datetime(2026, 9, 21, 8, 0, tzinfo=timezone.utc)

        def row(source: str, title: str, index: int) -> dict:
            return {
                "source": source,
                "title": title,
                "summary": title + " — potwierdzone wydarzenie z opisem i kontekstem.",
                "link": f"https://example.com/polityka/{index}",
                "image": f"https://example.com/{index}.jpg",
                "published_at": (now - timedelta(minutes=index)).isoformat(),
                "published_at_basis": "source",
            }

        candidates = [
            row(f"Source {index % 4}", f"Rząd przedstawił ważną ustawę numer {index}", index)
            for index in range(1, 13)
        ]
        candidates.append(
            row(
                "RMF24",
                "Rosja przeprowadziła kolejny atak rakietowy na Ukrainę",
                240,
            )
        )
        selected, _ = filtered_news.select_sections(
            [("polityka", "Polityka / Kraj", [])],
            {"polityka": candidates},
            {"sections": {}},
            now,
        )
        self.assertGreaterEqual(len(selected["polityka"]), 9)
        self.assertTrue(
            any(
                filtered_news.is_pl_ukraine_russia_war_story(story)
                for story in selected["polityka"]
            )
        )

    def test_pl_homepage_quota_beats_normal_lane_priority(self) -> None:
        now = datetime(2026, 9, 21, 8, 0, tzinfo=timezone.utc)
        domestic = {
            "source": "Source P",
            "publisher_source": "Source P",
            "title": "Rząd przedstawił nową ustawę podatkową",
            "summary": "Projekt ustawy zmienia zasady podatkowe i administracyjne.",
            "link": "https://example.com/domestic",
            "image": "https://example.com/domestic.jpg",
            "published_at": now.isoformat(),
            "published_at_basis": "source",
            "canonical_event_id": "evt_domestic",
            "corroboration_score": 60.0,
            "claim_adjusted_corroboration_score": 60.0,
            "independent_evidence_paths": 2,
            "claim_consistency_status": "consistent",
            "contradiction_score": 0.0,
            "provenance_role": "original",
            "origin_source": "Source P",
        }
        war = {
            "source": "RMF24",
            "publisher_source": "RMF24",
            "title": "Rosja przeprowadziła atak dronów na Ukrainę",
            "summary": "Wiadomość dotyczy działań wojennych Rosji przeciw Ukrainie.",
            "link": "https://example.com/ukraine-war",
            "image": "https://example.com/ukraine-war.jpg",
            "published_at": (now - timedelta(hours=2)).isoformat(),
            "published_at_basis": "source",
            "canonical_event_id": "evt_ukraine_war",
            "corroboration_score": 40.0,
            "claim_adjusted_corroboration_score": 40.0,
            "independent_evidence_paths": 1,
            "claim_consistency_status": "consistent",
            "contradiction_score": 0.0,
            "provenance_role": "original",
            "origin_source": "RMF24",
        }
        selected, diagnostics = homepage_ranked_select(
            {"polityka": [domestic, war]},
            {"polityka": "Polityka / Kraj"},
            limit=1,
            now=now,
        )
        self.assertEqual(len(selected), 1)
        self.assertTrue(filtered_news.is_pl_ukraine_russia_war_story(selected[0]))
        self.assertEqual(diagnostics["pl_ukraine_russia_war_selected"], 1)
        self.assertEqual(
            diagnostics["pl_ukraine_russia_war_policy_version"],
            filtered_news.PL_UKRAINE_RUSSIA_WAR_POLICY_VERSION,
        )

    def test_default_section_target_and_pl_ai_buffer(self) -> None:
        self.assertEqual(TARGET, 15)
        self.assertEqual(MIN_SECTION, 6)
        self.assertEqual(source_v3.base.PL_SECTION_TARGETS, {})
        self.assertEqual(source_v3.base.EN_SECTION_TARGETS, {})

    def test_pl_publication_minimums_match_editorial_contract(self) -> None:
        self.assertEqual(
            filtered_news.PL_SECTION_MINIMUMS,
            {section_id: 6 for section_id, _, _ in source_v3.base.PL},
        )

    def test_filtered_selector_caps_all_sections_at_fifteen(self) -> None:
        now = datetime(2026, 10, 11, 7, 0, tzinfo=timezone.utc)
        rows = [
            {
                "source": f"Independent {i % 10}",
                "title": f"Unique news event number {i}: new finding in a different region",
                "summary": f"Regional announcement number {i} with separately verified details.",
                "link": f"https://example.com/article-{i}",
                "image": f"https://example.com/image-{i}.jpg",
                "published_at": (now - timedelta(minutes=i)).isoformat(),
                "published_at_basis": "source",
            }
            for i in range(35)
        ]
        for section_id in ("health", "polityka"):
            selected, diagnostics = filtered_news.select_sections(
                [(section_id, "Section", [])], {section_id: rows},
                {"sections": {}}, now,
            )
            self.assertEqual(len(selected[section_id]), 15)
            self.assertEqual(diagnostics[section_id]["maximum"], 15)
            self.assertEqual(diagnostics[section_id]["minimum"], 6)

    def test_qualified_underfill_is_diagnostic_not_global_failure(self) -> None:
        now = datetime(2026, 10, 11, 7, 0, tzinfo=timezone.utc)
        story = {
            "source": "Independent",
            "title": "Istotna zmiana polityki zdrowotnej",
            "summary": "Ważna decyzja o nowym programie zdrowotnym.",
            "link": "https://example.com/news-health",
            "image": "https://example.com/news-health.jpg",
            "published_at": now.isoformat(),
        }
        selected, diagnostics = filtered_news.select_sections(
            [("zdrowie", "Zdrowie", [])], {"zdrowie": [story]},
            {"sections": {}}, now,
        )
        self.assertEqual(len(selected["zdrowie"]), 1)
        self.assertEqual(diagnostics["zdrowie"]["coverage"], "underfilled")

    def test_pl_economy_ai_crypto_detector(self) -> None:
        self.assertIsNotNone(filtered_news.AI_CRYPTO_RE.search("OpenAI rozwija nowy model AI"))
        self.assertIsNotNone(filtered_news.AI_CRYPTO_RE.search("Bitcoin rośnie po decyzji rynku"))
        self.assertIsNone(filtered_news.AI_CRYPTO_RE.search("Inflacja bazowa spadła w sierpniu"))

    def test_pl_ai_language_detector_catches_short_crypto_headlines(self) -> None:
        self.assertTrue(filtered_news._looks_english(
            "OKX looks to abstract blockchain mechanics to bring stablecoin balances to everyday consumers"
        ))
        self.assertTrue(filtered_news._looks_english(
            "Liquidations jump to $547 million as oil rally hits crypto market"
        ))
        self.assertFalse(filtered_news._looks_english(
            "Rząd USA przenosi ponad 100 milionów dolarów w BTC i BNB"
        ))

    def test_pl_ai_localization_contract_preserves_source_copy(self) -> None:
        story = {
            "title": "New artificial intelligence model will help doctors",
            "summary": "The new artificial intelligence system will help doctors with diagnosis.",
            "source": "Example",
            "link": "https://example.com/ai",
        }
        original = filtered_news._get_pl_ai_translator
        filtered_news._get_pl_ai_translator = lambda: (
            lambda text, **kwargs: [{"translation_text": "Polski: " + text}]
        )
        try:
            localized = filtered_news._localize_pl_ai_story(story)
        finally:
            filtered_news._get_pl_ai_translator = original
        self.assertEqual(localized["source_title"], story["title"])
        self.assertEqual(localized["source_summary"], story["summary"])
        self.assertTrue(localized["title"].startswith("Polski:"))
        self.assertTrue(localized["summary"].startswith("Polski:"))
        self.assertEqual(localized["pl_localization"], "local-argos-en-pl-title-summary-v1")

    def test_pl_ai_translation_failure_does_not_consume_slots(self) -> None:
        now = datetime(2026, 12, 26, 12, 0, tzinfo=timezone.utc)
        desk = "ai-technologia-krypto"
        def story(title, summary, name):
            return {"title": title, "summary": summary, "source": name,
                    "link": f"https://example.com/{name}",
                    "image": f"https://example.com/{name}.jpg",
                    "published_at": now.isoformat(), "published_at_basis": "source"}
        broken = story("The new AI model will detect malware", "The model will detect malware.", "broken")
        native = story("Bitcoin rośnie po decyzji banku", "Polski raport o rynku kryptowalut.", "native")
        with patch.object(filtered_news, "_looks_english", side_effect=lambda text: text.startswith("The")), \
             patch.object(filtered_news, "_get_pl_ai_translator", side_effect=pickle.UnpicklingError("checkpoint")):
            selected, health = filtered_news.select_sections(
                [("polityka", "Polityka", []), (desk, "AI", [])],
                {desk: [broken, native]}, {"sections": {}}, now)
        self.assertEqual(selected[desk], [native])
        self.assertEqual(health[desk]["localization_error_count"], 1)
        self.assertEqual(health[desk]["source_mix"], {"native": 1})
        self.assertEqual(health[desk]["fresh_count"], 1)

    def test_pl_ai_rejects_unchanged_english(self) -> None:
        text = "The new AI model will detect malware"
        with patch.object(filtered_news, "_looks_english", return_value=True), \
             patch.object(filtered_news, "_get_pl_ai_translator",
                          return_value=lambda text, **kwargs: [{"translation_text": text}]):
            with self.assertRaises(ValueError):
                filtered_news._translate_pl_ai_text(text, 128)

    def test_pl_ai_summary_failure_is_atomic(self) -> None:
        story = {"title": "The AI model", "summary": "The model helps clinicians."}
        translator = unittest.mock.Mock(side_effect=[
            [{"translation_text": "Model AI"}], pickle.UnpicklingError("checkpoint")
        ])
        with patch.object(filtered_news, "_looks_english", return_value=True), \
             patch.object(filtered_news, "_get_pl_ai_translator", return_value=translator):
            with self.assertRaises(pickle.UnpicklingError):
                filtered_news._localize_pl_ai_story(story)
        self.assertEqual(story, {"title": "The AI model", "summary": "The model helps clinicians."})

    def test_parse_entry_time_uses_feed_timestamp(self) -> None:
        entry = SimpleNamespace(published_parsed=(2026, 8, 3, 6, 30, 0, 0, 0, 0))
        value = parse_entry_time(entry)
        self.assertEqual(value, datetime(2026, 8, 3, 6, 30, tzinfo=timezone.utc))

    def test_identity_ignores_tracking_query(self) -> None:
        first = normalized_identity({"link": "https://example.com/story?utm_source=rss"})
        second = normalized_identity({"link": "https://example.com/story?source=home"})
        self.assertEqual(first, second)

    def test_section_uses_recent_previous_items_only_as_bounded_fallback(self) -> None:
        now = datetime(2026, 8, 3, 8, 0, tzinfo=timezone.utc)
        config = [("section", "Section", [("Example", "https://example.com/rss")])]
        fetched = {
            "section": [
                {"title": f"Fresh {index}", "link": f"https://example.com/fresh-{index}", "image": f"https://example.com/fresh-{index}.jpg", "source": "Example", "summary": "Fresh", "published_at": now.isoformat(), "published_at_basis": "source"}
                for index in range(MIN_SECTION - 1)
            ]
        }
        previous = {
            "sections": {
                "section": [
                    {"title": "Previous", "link": "https://example.com/previous", "image": "https://example.com/previous.jpg", "source": "Example", "summary": "Previous", "published_at": (now - timedelta(hours=3)).isoformat()}
                ]
            }
        }
        sections, health = select_sections(config, fetched, previous, now)
        self.assertEqual(len(sections["section"]), MIN_SECTION)
        self.assertEqual(health["section"]["carried_count"], 1)

    def test_homepage_topic_guard_collapses_same_source_noise_package(self) -> None:
        first = {
            "source": "Nauka w Polsce",
            "category": "Zdrowie",
            "title": "Eksperci: zmiany prawne to najskuteczniejszy sposób walki z hałasem w naszym otoczeniu",
            "summary": "Eksperci omawiają ograniczanie hałasu środowiskowego.",
            "published_at": "2026-09-18T10:50:00+00:00",
            "link": "https://example.com/halas-prawo",
        }
        second = {
            "source": "Nauka w Polsce",
            "category": "Zdrowie",
            "title": "Skąd się bierze hałas w miastach?",
            "summary": "Źródła hałasu w przestrzeni miejskiej.",
            "published_at": "2026-09-18T10:40:00+00:00",
            "link": "https://example.com/halas-miasta",
        }
        self.assertTrue(same_topic(first, second))

    def test_homepage_topic_guard_does_not_merge_unrelated_person_stories(self) -> None:
        first = {
            "source": "Example",
            "category": "Polityka",
            "title": "Trump spotka się z premierem Kanady",
            "summary": "Rozmowy dotyczą handlu.",
            "published_at": "2026-09-18T10:50:00+00:00",
            "link": "https://example.com/trump-kanada",
        }
        second = {
            "source": "Example",
            "category": "Polityka",
            "title": "Trump komentuje wyniki wyborów w Kalifornii",
            "summary": "Prezydent odniósł się do głosowania.",
            "published_at": "2026-09-18T10:40:00+00:00",
            "link": "https://example.com/trump-kalifornia",
        }
        self.assertFalse(same_topic(first, second))

    def test_homepage_ranker_prefers_global_quality_and_suppresses_topic_duplicate(self) -> None:
        now = datetime(2026, 9, 19, 12, 0, tzinfo=timezone.utc)
        def row(source: str, title: str, idx: int, section: str, summary: str | None = None) -> dict:
            return {
                "source": source,
                "publisher_source": source,
                "title": title,
                "summary": summary or (title + " — pełny opis materiału z dodatkowymi faktami i kontekstem."),
                "link": f"https://example.com/{section}/{idx}",
                "image": f"https://example.com/{idx}.jpg",
                "published_at": (now - timedelta(minutes=idx)).isoformat(),
                "published_at_basis": "source",
                "canonical_event_id": f"evt_{section}_{idx}",
                "corroboration_score": 50.0,
                "claim_adjusted_corroboration_score": 50.0,
                "independent_evidence_paths": 2,
                "claim_consistency_status": "consistent",
                "contradiction_score": 0.0,
                "provenance_role": "original",
                "origin_source": source,
            }
        sections = {
            "zdrowie": [
                row("Nauka w Polsce", "Eksperci: jak ograniczyć hałas w naszym otoczeniu", 1, "zdrowie"),
                row("Nauka w Polsce", "Skąd się bierze hałas w miastach?", 2, "zdrowie"),
                row("Nauka w Polsce", "Nowa metoda obrazowania komórek", 3, "zdrowie"),
            ],
            "polityka": [
                row("Source P", "Parlament przyjął ustawę o cyberbezpieczeństwie", 10, "polityka"),
                row("Source P", "Rząd przedstawił plan energetyczny", 11, "polityka"),
                row("Source P2", "Samorządy dostaną nowe finansowanie", 12, "polityka"),
                row("Source P2", "Ministerstwo zmienia zasady zamówień", 13, "polityka"),
            ],
            "ekonomia": [
                row("Source E", "Inflacja spadła poniżej prognoz", 20, "ekonomia"),
                row("Source E", "Bank centralny utrzymał stopy procentowe", 21, "ekonomia"),
                row("Source E2", "Eksport przemysłowy przyspieszył", 22, "ekonomia"),
                row("Source E2", "Rynek pracy dodał nowe etaty", 23, "ekonomia"),
            ],
            "nauka": [
                row("Source N", "Teleskop wykrył atmosferę odległej planety", 30, "nauka"),
                row("Source N", "Nowy materiał magazynuje energię cieplną", 31, "nauka"),
                row("Source N2", "Badacze opisali mechanizm regeneracji nerwów", 32, "nauka"),
                row("Source N2", "Robot laboratoryjny przyspiesza syntezę leków", 33, "nauka"),
            ],
            "sport": [
                row("Source S", "Polska wygrała mecz kwalifikacyjny", 40, "sport"),
                row("Source S", "Rekord kraju w biegu na 400 metrów", 41, "sport"),
                row("Source S2", "Tenisista awansował do finału turnieju", 42, "sport"),
                row("Source S2", "Kolarz wygrał etap wyścigu", 43, "sport"),
            ],
        }
        selected, diagnostics = homepage_ranked_select(
            sections,
            {key: key.title() for key in sections},
            limit=12,
            now=now,
        )
        titles = [item["title"] for item in selected]
        noise_count = sum("hałas" in title.casefold() for title in titles)
        self.assertEqual(len(selected), 12)
        self.assertEqual(noise_count, 1)
        self.assertEqual(diagnostics["version"], "homepage-editorial-v6")
        self.assertLessEqual(max(diagnostics["source_mix"].values()), 3)

    def test_homepage_lane_uses_semantics_across_source_desks(self) -> None:
        geopolitical_business_story = {
            "title": "Przełomowe porozumienie w sprawie Grenlandii. Donald Trump komentuje umowę",
            "summary": "USA zawarły międzynarodowe porozumienie dotyczące bezpieczeństwa Grenlandii.",
        }
        health_science_story = {
            "title": "Przewlekły stres niszczy serce. Kolejne badania to potwierdzają",
            "summary": "Badacze opisują wpływ przewlekłego stresu na ryzyko chorób serca.",
        }
        ai_science_story = {
            "title": "OpenAI prezentuje nowy model AI do pracy z kodem",
            "summary": "Nowy model sztucznej inteligencji ma lepiej wykonywać zadania programistyczne.",
        }
        business_ai_product_story = {
            "title": "OpenAI prezentuje nowy model do programowania",
            "summary": "Nowy model AI ma poprawić pracę z kodem i agentami.",
        }
        economic_ai_story = {
            "title": "Spółki technologiczne zwiększają wydatki na AI",
            "summary": "Nakłady inwestycyjne wpływają na wyniki i wyceny firm.",
        }

        self.assertEqual(
            source_v3.homepage_lane(geopolitical_business_story, "ekonomia"),
            "geopolityka",
        )
        self.assertEqual(
            source_v3.homepage_lane(health_science_story, "nauka"),
            "zdrowie",
        )
        self.assertEqual(
            source_v3.homepage_lane(ai_science_story, "nauka"),
            "ai_technologia",
        )
        self.assertEqual(
            source_v3.homepage_lane(business_ai_product_story, "ekonomia"),
            "ai_technologia",
        )
        self.assertEqual(
            source_v3.homepage_lane(economic_ai_story, "ekonomia"),
            "ekonomia",
        )

    def test_homepage_priority_order_and_sport_hard_cap(self) -> None:
        now = datetime(2026, 9, 19, 12, 0, tzinfo=timezone.utc)

        def row(source: str, title: str, idx: int, section: str, score: float = 50.0) -> dict:
            return {
                "source": source,
                "publisher_source": source,
                "title": title,
                "summary": title + " — pełny opis materiału z dodatkowymi faktami i kontekstem.",
                "link": f"https://priority.example.com/{section}/{idx}",
                "image": f"https://priority.example.com/{idx}.jpg",
                "published_at": (now - timedelta(minutes=idx)).isoformat(),
                "published_at_basis": "source",
                "canonical_event_id": f"evt_priority_{section}_{idx}",
                "corroboration_score": score,
                "claim_adjusted_corroboration_score": score,
                "independent_evidence_paths": 2,
                "claim_consistency_status": "consistent",
                "contradiction_score": 0.0,
                "provenance_role": "original",
                "origin_source": source,
            }

        sections = {
            "polityka": [
                row("P1", "Sejm przyjął ustawę o finansowaniu samorządów", 1, "polityka"),
                row("P2", "Rząd przedstawił nową reformę administracji", 2, "polityka"),
                row("G1", "Rosja przeprowadziła atak rakietowy na Ukrainę", 3, "polityka"),
                row("G2", "NATO wzmacnia obronę granicy z Rosją", 4, "polityka"),
            ],
            "ekonomia": [
                row("E1", "Inflacja spadła poniżej prognoz", 10, "ekonomia"),
                row("E2", "Bank centralny utrzymał stopy procentowe", 11, "ekonomia"),
                row("E3", "Eksport przemysłowy przyspieszył", 12, "ekonomia"),
            ],
            "nauka": [
                row("A1", "OpenAI prezentuje nowy model AI", 20, "nauka"),
                row("A2", "Nowy system sztucznej inteligencji wspiera diagnostykę", 21, "nauka"),
                row("N1", "Teleskop wykrył atmosferę odległej planety", 22, "nauka"),
                row("N2", "Badacze opisali nowy materiał kwantowy", 23, "nauka"),
            ],
            "zdrowie": [
                row("H1", "Nowe badanie nad profilaktyką chorób serca", 30, "zdrowie"),
                row("H2", "Lekarze opisali skuteczniejszą terapię", 31, "zdrowie"),
            ],
            "sport": [
                row(f"S{i}", f"Sportowy wynik numer {i}", 40 + i, "sport", score=99.0)
                for i in range(1, 7)
            ],
        }

        selected, diagnostics = homepage_ranked_select(
            sections,
            {key: key.title() for key in sections},
            limit=12,
            now=now,
        )
        lanes = [story["homepage_lane"] for story in selected]
        lane_order = {lane: index for index, lane in enumerate(source_v3.HOMEPAGE_PRIORITY_ORDER)}

        self.assertEqual(len(selected), 12)
        self.assertEqual(lanes, sorted(lanes, key=lambda lane: lane_order[lane]))
        self.assertLessEqual(lanes.count("sport"), 3)
        self.assertIn("polityka", lanes)
        self.assertIn("geopolityka", lanes)
        self.assertIn("ekonomia", lanes)
        self.assertIn("ai_technologia", lanes)
        self.assertIn("nauka", lanes)
        self.assertIn("zdrowie", lanes)
        self.assertIn("sport", lanes)
        self.assertEqual(diagnostics["sport_hard_cap"], 3)
        self.assertEqual(
            diagnostics["priority_order"],
            list(source_v3.HOMEPAGE_PRIORITY_ORDER),
        )

    def test_homepage_runtime_reserve_uses_same_topic_dedupe_as_visible_home(self) -> None:
        now = datetime(2026, 9, 19, 12, 0, tzinfo=timezone.utc)

        def row(source: str, title: str, idx: int, section: str) -> dict:
            return {
                "source": source,
                "publisher_source": source,
                "title": title,
                "summary": title + " — pełny opis materiału z dodatkowymi faktami i kontekstem.",
                "link": f"https://example.com/{section}/{idx}",
                "image": f"https://example.com/{idx}.jpg",
                "published_at": (now - timedelta(minutes=idx)).isoformat(),
                "published_at_basis": "source",
                "canonical_event_id": f"evt_{section}_{idx}",
                "corroboration_score": 50.0,
                "claim_adjusted_corroboration_score": 50.0,
                "independent_evidence_paths": 2,
                "claim_consistency_status": "consistent",
                "contradiction_score": 0.0,
                "provenance_role": "original",
                "origin_source": source,
            }

        sections = {
            "zdrowie": [
                row("Nauka w Polsce", "Eksperci: zmiany prawne to najskuteczniejszy sposób walki z hałasem w naszym otoczeniu", 1, "zdrowie"),
                row("Nauka w Polsce", "Skąd się bierze hałas w miastach?", 2, "zdrowie"),
                row("Nauka w Polsce", "Nowa metoda obrazowania komórek", 3, "zdrowie"),
                row("Health 2", "Nowe badanie nad snem", 4, "zdrowie"),
                row("Health 3", "Program szczepień sezonowych", 5, "zdrowie"),
            ],
            "polityka": [
                row("P1", "Parlament przyjął ustawę o cyberbezpieczeństwie", 10, "polityka"),
                row("P1", "Rząd przedstawił plan energetyczny", 11, "polityka"),
                row("P2", "Samorządy dostaną nowe finansowanie", 12, "polityka"),
                row("P2", "Ministerstwo zmienia zasady zamówień", 13, "polityka"),
                row("P3", "Senat przyjął poprawki do ustawy", 14, "polityka"),
            ],
            "ekonomia": [
                row("E1", "Inflacja spadła poniżej prognoz", 20, "ekonomia"),
                row("E1", "Bank centralny utrzymał stopy procentowe", 21, "ekonomia"),
                row("E2", "Eksport przemysłowy przyspieszył", 22, "ekonomia"),
                row("E2", "Rynek pracy dodał nowe etaty", 23, "ekonomia"),
                row("E3", "Produkcja przemysłowa wzrosła", 24, "ekonomia"),
            ],
            "nauka": [
                row("N1", "Teleskop wykrył atmosferę odległej planety", 30, "nauka"),
                row("N1", "Nowy materiał magazynuje energię cieplną", 31, "nauka"),
                row("N2", "Badacze opisali mechanizm regeneracji nerwów", 32, "nauka"),
                row("N2", "Robot laboratoryjny przyspiesza syntezę leków", 33, "nauka"),
                row("N3", "Nowy detektor mierzy promieniowanie kosmiczne", 34, "nauka"),
            ],
            "sport": [
                row("S1", "Polska wygrała mecz kwalifikacyjny", 40, "sport"),
                row("S1", "Rekord kraju w biegu na 400 metrów", 41, "sport"),
                row("S2", "Tenisista awansował do finału turnieju", 42, "sport"),
                row("S2", "Kolarz wygrał etap wyścigu", 43, "sport"),
                row("S3", "Siatkarki wygrały turniej", 44, "sport"),
            ],
        }
        labels = {key: key.title() for key in sections}
        visible = source_v3.homepage_round_robin(sections, labels, limit=12, now=now)
        reserve = list(source_v3._LAST_HOMEPAGE_RESERVE)
        titles = [item["title"] for item in visible + reserve]

        self.assertEqual(len(visible), 12)
        self.assertGreaterEqual(len(reserve), 1)
        self.assertEqual(sum("hałas" in title.casefold() for title in titles), 1)
        diagnostics = source_v3._LAST_HOMEPAGE_DIAGNOSTICS
        self.assertEqual(diagnostics["runtime_backfill_policy"], "approved_home_reserve_only")
        self.assertEqual(diagnostics["reserve_count"], len(reserve))



    def test_public_web_health_regexes_match_realistic_article_urls(self):
        termedia = filtered_news.PUBLIC_WEB_HEALTH_SOURCES["Termedia Menedżer Zdrowia"]["href_re"]
        rynek = filtered_news.PUBLIC_WEB_HEALTH_SOURCES["Rynek Zdrowia Aktualności"]["href_re"]
        self.assertIsNotNone(termedia.search('/mz/Nowe-zalecenia-dla-pacjentow,12345.html'))
        self.assertIsNotNone(termedia.search('https://www.termedia.pl/mz/Nowe-zalecenia-dla-pacjentow,12345.html'))
        self.assertIsNotNone(rynek.search('/Serwis-Kardiologia/Nowe-zalecenia-dla-pacjentow%2C289317%2C1014.html'))
        self.assertIsNotNone(rynek.search('https://www.rynekzdrowia.pl/Serwis-Kardiologia/Nowe-zalecenia-dla-pacjentow%2C289317%2C1014.html'))
        self.assertIsNotNone(rynek.search('/Serwis-Kardiologia/Nowe-zalecenia-dla-pacjentow,289317,1014.html'))

if __name__ == "__main__":
    unittest.main()
