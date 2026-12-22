"""Unit tests for the Stage 1 rule NicheClassifier (issue #20, ADR 0008)."""

from __future__ import annotations

import ast
import shutil
import time
from pathlib import Path

import pytest

from uirasu.config import ConfigError, load_config
from uirasu.domain.niche import (
    UNCATEGORIZED,
    Niche,
    NicheAssignment,
    RuleNicheClassifier,
    fill_uncategorized,
)
from uirasu.ports.classifier import NicheClassifier

EXAMPLES = Path(__file__).resolve().parents[2] / "config" / "examples"
SRC = Path(__file__).resolve().parents[2] / "src" / "uirasu"

HARDWARE = Niche(
    id="hardware",
    name="PC hardware",
    keywords=("ssd", "placa de video"),
    brands=("kingston",),
    exclusions=("capa",),
    priority=20,
)
PERIPHERALS = Niche(
    id="peripherals",
    name="Peripherals",
    keywords=("mouse", "teclado"),
    brands=("logitech",),
    priority=10,
)
CLASSIFIER = RuleNicheClassifier([PERIPHERALS, HARDWARE])


def niche_of(title: str, classifier: RuleNicheClassifier = CLASSIFIER) -> str:
    return classifier.classify(title).niche


@pytest.mark.unit
class TestMatching:
    """Keywords and brands match whole words after diacritics and case are folded."""

    @pytest.mark.parametrize(
        ("title", "expected"),
        [
            ("SSD Kingston NV2 1TB", "hardware"),
            ("Placa de Vídeo RTX 4070", "hardware"),
            ("PLACA DE VIDEO rtx 4070", "hardware"),
            ("Kingston Fury 16GB", "hardware"),
            ("Mouse sem fio", "peripherals"),
            ("Logitech G203", "peripherals"),
            ("Teclado-mecânico ABNT2", "peripherals"),
        ],
    )
    def test_keyword_or_brand(self, title: str, expected: str) -> None:
        assert niche_of(title) == expected

    def test_reason_names_the_rule(self) -> None:
        assert CLASSIFIER.classify("Placa de Vídeo RTX 4070") == NicheAssignment(
            "hardware", "matched 'placa de video'"
        )

    @pytest.mark.parametrize("title", ["Placa mãe", "Video game", "Mousepad", "SSDX 2"])
    def test_partial_words_do_not_match(self, title: str) -> None:
        assert niche_of(title) == UNCATEGORIZED

    @pytest.mark.parametrize(
        ("title", "expected"),
        [
            ("SSDs baratos", "hardware"),
            ("Teclados mecânicos", "peripherals"),
            ("Placas de vídeo usadas", "hardware"),
            ("Kit 3 Capas para SSD Kingston", UNCATEGORIZED),
        ],
    )
    def test_simple_plurals_match_rules_and_exclusions(self, title: str, expected: str) -> None:
        assert niche_of(title) == expected

    @pytest.mark.parametrize(
        "title", ["Intel™ SSD 670p", "Kingston™ NV2", "Placa de Vídeo™ RTX 4070", "Kingston® NV2"]
    )
    def test_trademark_signs_do_not_glue_to_words(self, title: str) -> None:
        assert niche_of(title) == "hardware"

    def test_phrase_words_must_be_consecutive(self) -> None:
        assert niche_of("Placa de som com video") == UNCATEGORIZED


@pytest.mark.unit
class TestExclusionsAndPrecedence:
    """Exclusions cancel their own niche; the highest priority wins; ties go to the first."""

    def test_exclusion_overrides_a_keyword_match(self) -> None:
        assert niche_of("Capa para SSD externo") == UNCATEGORIZED

    def test_exclusion_only_cancels_its_own_niche(self) -> None:
        assert niche_of("Capa de teclado e mouse") == "peripherals"

    def test_excluded_higher_priority_niche_falls_back_to_the_next(self) -> None:
        """'SSD' matches hardware (priority 20) but 'capa' excludes it; mouse is peripherals."""
        assert niche_of("Capa para SSD + Mouse") == "peripherals"

    def test_highest_priority_wins_whatever_the_order(self) -> None:
        title = "Kit teclado + SSD Kingston"
        assert niche_of(title) == "hardware"
        assert niche_of(title, RuleNicheClassifier([HARDWARE, PERIPHERALS])) == "hardware"

    def test_equal_priority_goes_to_the_niche_declared_first(self) -> None:
        a = Niche(id="a", name="A", keywords=("ssd",))
        b = Niche(id="b", name="B", keywords=("ssd",))
        assert niche_of("SSD 1TB", RuleNicheClassifier([a, b])) == "a"
        assert niche_of("SSD 1TB", RuleNicheClassifier([b, a])) == "b"

    def test_unmatched_offer_gets_the_explicit_uncategorized_niche(self) -> None:
        result = CLASSIFIER.classify("Geladeira Frost Free")
        assert result == NicheAssignment(UNCATEGORIZED, "no niche rule matched")
        assert result.is_uncategorized
        assert not CLASSIFIER.classify("SSD 1TB").is_uncategorized

    def test_empty_title_is_uncategorized(self) -> None:
        assert niche_of("  ") == UNCATEGORIZED


@pytest.mark.unit
class TestValidation:
    """Niche rules and the classifier refuse impossible values."""

    @pytest.mark.parametrize(
        ("kwargs", "message"),
        [
            ({"id": "Hardware"}, "lowercase identifier"),
            ({"id": UNCATEGORIZED}, "reserved"),
            ({"name": " "}, "name must be a non-empty string"),
            ({"priority": "1"}, "priority must be an int"),
            ({"priority": True}, "priority must be an int"),
            ({"keywords": "ssd"}, "collection of phrases"),
            ({"keywords": (1,)}, "must contain strings"),
            ({"keywords": ("!!",)}, "no letters or digits"),
            ({"keywords": ("C++",)}, "single character"),
            ({"exclusions": ("---",)}, "no letters or digits"),
            ({"keywords": (), "brands": ()}, "needs at least one keyword or brand"),
        ],
    )
    def test_invalid_niche(self, kwargs: dict[str, object], message: str) -> None:
        base: dict[str, object] = {"id": "hw", "name": "HW", "keywords": ("ssd",)}
        base.update(kwargs)
        with pytest.raises(ValueError, match=message):
            Niche(**base)  # type: ignore[arg-type]

    def test_generators_are_read_once(self) -> None:
        niche = Niche(
            id="hw",
            name="HW",
            keywords=(k for k in ["ssd"]),  # type: ignore[arg-type]
            brands=("kingston",),
            exclusions=(e for e in ["capa"]),  # type: ignore[arg-type]
        )
        assert (niche.keywords, niche.exclusions) == (("ssd",), ("capa",))
        assert niche_of("SSD", RuleNicheClassifier([niche])) == "hw"
        assert niche_of("Capa SSD", RuleNicheClassifier([niche])) == UNCATEGORIZED

    def test_classifier_needs_unique_niches(self) -> None:
        with pytest.raises(ValueError, match="unique"):
            RuleNicheClassifier([HARDWARE, HARDWARE])
        with pytest.raises(ValueError, match="Niche values"):
            RuleNicheClassifier(["hardware"])  # type: ignore[list-item]

    def test_title_must_be_text(self) -> None:
        with pytest.raises(TypeError):
            CLASSIFIER.classify(None)  # type: ignore[arg-type]


@pytest.mark.unit
class TestPortAndConfiguration:
    """The rule classifier is a NicheClassifier built only from niches.toml."""

    def test_rule_classifier_satisfies_the_port(self) -> None:
        assert isinstance(CLASSIFIER, NicheClassifier)

    def test_built_from_the_example_configuration(self) -> None:
        classifier = load_config(EXAMPLES).niche_classifier()
        assert len(classifier.niches) == 27
        examples = {
            "Placa de Vídeo RTX 4070 Nvidia": "hardware",
            "Gabinete Gamer Mid Tower Vidro": "hardware",
            "Capa para SSD externo": UNCATEGORIZED,
            "Mouse Logitech G203": "peripherals",
            "Notebook Gamer RTX 4050": "notebooks",
            "Tênis Nike Revolution 7 Masculino": "fashion",
            "Camisetas Básicas Kit 3": "fashion",
            "Whey Protein Max Titanium 900g": "supplements",
            "Creatina Monohidratada 300g": "supplements",
            "Pokémon TCG Elite Trainer Box": "collectibles",
            "Jogo Pokémon Scarlet Nintendo Switch": "games",
            "Jogo de Panelas Tramontina": "kitchen_home",
            "Lavadora de Alta Pressão WAP": "tools",
            "CUPONS Black Friday na loja": "store_campaigns",
        }
        for title, niche in examples.items():
            assert niche_of(title, classifier) == niche, title

    def test_no_niche_list_is_hardcoded_in_python(self) -> None:
        """Acceptance criterion: niche rules come only from TOML, never from source code."""
        config = load_config(EXAMPLES)
        rule_words = {
            value.casefold()
            for niche in config.niches
            for value in (niche.id, niche.name, *niche.keywords, *niche.brands, *niche.exclusions)
        }
        for path in (
            SRC / "domain" / "niche.py",
            SRC / "ports" / "classifier.py",
            SRC / "config" / "loader.py",
        ):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            literals = [
                node.value.casefold()
                for node in ast.walk(tree)
                if isinstance(node, ast.Constant) and isinstance(node.value, str)
            ]
            assert not rule_words & set(literals), path

    def test_invalid_niches_fail_at_load_time_with_file_and_key(self, tmp_path: Path) -> None:
        for niche_id, extra in (("uncategorized", ""), ("hw", 'exclusions = ["---"]\n')):
            target = tmp_path / niche_id
            shutil.copytree(EXAMPLES, target)
            (target / "niches.toml").write_text(
                f'[[niches]]\nid = "{niche_id}"\nname = "X"\nkeywords = ["ssd"]\n{extra}',
                encoding="utf-8",
            )
            with pytest.raises(ConfigError, match=r"^niches\.toml: niches\[0\]"):
                load_config(target)

    def test_many_niches_stay_fast(self) -> None:
        niches = [
            Niche(id=f"n{i}", name=f"N{i}", keywords=tuple(f"w{i}x{j}" for j in range(60)))
            for i in range(50)
        ]
        classifier = RuleNicheClassifier(niches)
        start = time.perf_counter()
        for _ in range(50):
            classifier.classify("nothing here matches any of the rules at all")
        # A generous bound: CI runners with coverage tracing are ~20x slower than a laptop
        # (2.4 s for 200 calls). This only guards against a catastrophic regression.
        assert time.perf_counter() - start < 10.0


# Titles from the PR #94 review: ambiguous short words and accessories must not steal offers.
SAMPLE_TITLES = {
    "Webcam Logitech C920s Pro Full HD 1080p": "peripherals",
    "Câmera de Segurança Wi-Fi Intelbras Full HD 1080p": "smart_home",
    "Fonte Carregador USB-C Turbo 30W": "power",
    "Fonte Bebedouro Automático para Gatos 2L": "pets",
    "Oferta terá cupom especial às 20h": "store_campaigns",
    "Cooler Térmico 34 Litros para Praia": "sports",
    "Camisa Seleção Brasileira Nike Torcedor Fan": "fashion",
    "Tablet Samsung Galaxy Tab S9 FE 128GB": "tablets",
    "Tablet Xiaomi Redmi Pad SE 11": "tablets",
    "Fone de Ouvido Samsung Galaxy Buds FE": "audio",
    "Carregador Turbo Original iPhone USB-C 20W": "power",
    "Ar Condicionado Split Inverter 12000 BTUs com Controle Remoto": "appliances",
    "Desodorante Rexona Clinical Controle de Transpiração": "beauty",
    "Jogo de Facas Tramontina 6 Peças": "kitchen_home",
    "Jogo de Ferramentas 100 Peças com Maleta": "tools",
    "Pilha Alcalina Duracell AA Blister com 4 Unidades": "power",
    "Sérum Booster Facial Vitamina C 30ml": "beauty",
    "Perfume Importado Miniatura 15ml": "beauty",
    "Camiseta Pokémon Pikachu Algodão": "fashion",
    "Teclado Mecânico Gamer Corsair K70 RGB": "peripherals",
    "Cadeira Gamer Corsair T3 Rush": "furniture",
    "Monitor de Áudio Edifier R1000T4 24W RMS": "audio",
    "Soundbar JBL Cinema SB180 para TV": "audio",
    "Rack para TV até 65 Polegadas": "furniture",
    "Monitor de Pressão Arterial Digital Omron": UNCATEGORIZED,
    "Sérum Facial Vitamina C 10%": "beauty",
    "Hidratante Corporal Nivea com Colágeno": "beauty",
    "Ração Golden Cães Adultos com Vitamina E": "pets",
    "Fone de Ouvido Bluetooth JBL com Microfone": "audio",
    "Aspirador de Pó Robô com Alexa": "appliances",
    "Carregador para Notebook Dell 65W": "power",
    "Capinha para iPad Air 5": UNCATEGORIZED,
    "Capa de Silicone para AirPods Pro 2": UNCATEGORIZED,
    "Cupom válido até meia-noite na loja": "store_campaigns",
    "Relógio de Parede Analógico 30cm": "kitchen_home",
    "Vinho Tinto Seco Serra Gaúcha 750ml": "groceries",
    "Blusa Feminina Manga Longa Algodão": "fashion",
    "Cadeira de Carro para Bebê 0 a 36kg": "toys_baby",
    "Moedor de Café Elétrico Hamilton Beach": "kitchen_home",
    "Gabinete PC Game RGB Vidro Temperado": "hardware",
    "Console Central Automotivo Fiat Uno": "automotive",
    "Mochila para Notebook Dell 15.6": "fashion",
    "Mochila Dell para Notebook 15.6": "fashion",
    "Jogo God of War Ragnarok PS5": "games",
    "Controle DualSense PS5 Branco": "games",
    "Pokémon TCG Minilata Celebração 30 Anos": "collectibles",
    "Whey Protein Concentrado 900g": "supplements",
    "Tênis Olympikus Corre 3 Masculino": "fashion",
    # Second review round.
    "Notebook Gamer Acer Nitro V15 RTX 4050 Teclado Retroiluminado": "notebooks",
    "Notebook Samsung Galaxy Book4 Core i5 Teclado Retroiluminado": "notebooks",
    "Lava e Seca LG VC4 11kg Smart Steam Inverter": "appliances",
    "SSD 1TB Kingston Fury Renegade NVMe M.2 para PS5": "hardware",
    "Fone de Ouvido Gamer JBL Quantum 50 para PS5 Xbox Switch": "audio",
    "Cabo HDMI 2.1 8K 2m para PS5 Xbox Series X": "peripherals",
    "Furadeira Parafusadeira sem Fio Bosch 12V com Carregador e Bateria": "tools",
    "Barbeador Elétrico Philips OneBlade com Carregador USB": "beauty",
    "Aspirador de Pó Vertical sem Fio Electrolux com Carregador": "appliances",
    "Mini Liquidificador Portátil Recarregável com Cabo USB": "kitchen_home",
    "Relógio de Parede Analógico a Pilha 30cm": "kitchen_home",
    "Cabo HDMI 2.1 4K 2 Metros para TV e Monitor": "peripherals",
    "Estante Home Theater para TV até 65 Polegadas": "furniture",
    "Apple TV 4K 64GB Wi-Fi 3ª Geração": UNCATEGORIZED,
    "Power Bank Baseus 20000mAh 65W para Celular e iPhone": "power",
    "Microfone de Lapela sem Fio Boya para Celular iPhone": "peripherals",
    "Caixa de Som Inteligente Amazon Echo Dot 5ª Geração com Alexa": "smart_home",
    "Box Harry Potter Coleção Especial 7 Livros Capa Dura": "books",
    "Pelúcia Pokémon Pikachu 30cm Original": UNCATEGORIZED,
    "Clipe Prendedor de Papel Binder 32mm Caixa com 12": UNCATEGORIZED,
    "Kit 10 Potes Herméticos de Vidro para Micro-ondas e Freezer": "kitchen_home",
    "Organizador de Geladeira Acrílico Empilhável Kit 4": "kitchen_home",
    "Liquidação Bota-Fora de Estoque com Cupom Extra": "store_campaigns",
    "Raquete de Tênis Wilson Federer Team": "sports",
    "Vinho Tinto Seco Meia Garrafa 375ml": "groceries",
    "Rack de Teto Automotivo Travessa Alumínio": "automotive",
    "Cadeira Dobrável de Camping com Porta Copos": "sports",
    "Taça de Vinho Cristal Bohemia 6 Peças 450ml": "kitchen_home",
    "Adega Climatizada Brastemp 12 Garrafas de Vinho": "appliances",
    "Prensa Francesa Vidro para Café 600ml": "kitchen_home",
    "Livro Infantil O Pequeno Príncipe Ilustrado": "books",
    "Manga de Confeitar Silicone Reutilizável com Bicos": "kitchen_home",
    "Suplemento Vitamínico Organnact para Cães e Gatos": "pets",
    "Controle sem Fio para Portão Eletrônico PPA 433MHz": UNCATEGORIZED,
}


@pytest.mark.unit
@pytest.mark.parametrize(("title", "niche"), list(SAMPLE_TITLES.items()))
def test_sample_taxonomy_on_realistic_titles(title: str, niche: str) -> None:
    classifier = load_config(EXAMPLES).niche_classifier()
    assert niche_of(title, classifier) == niche


COMBO = RuleNicheClassifier(
    (
        Niche(
            "notebooks",
            "Notebooks",
            ("notebook", "laptop"),
            exclusions=("cooler", "mochila"),
            priority=60,
            combo_keywords=("notebook", "laptop"),
        ),
        Niche(
            "tablets",
            "Tablets",
            ("tablet", "galaxy tab"),
            exclusions=("capa", "teclado"),
            priority=58,
            combo_keywords=("tablet", "galaxy tab"),
        ),
        Niche(
            "phones",
            "Phones",
            ("celular", "smartphone"),
            exclusions=("tablet", "tab", "carregador"),
            priority=55,
            combo_keywords=("celular", "smartphone"),
        ),
        Niche("peripherals", "Peripherals", ("mouse",), priority=25),
    )
)


@pytest.mark.unit
@pytest.mark.parametrize(
    ("title", "niche", "also"),
    [
        ("Tablet e notebook", "notebooks", "tablets"),
        ("Notebook Dell 15 + Tablets Samsung", "notebooks", "tablets"),
        ("Kit Laptop & Celular", "notebooks", "phones"),
        # "tab" and "tablet" exclude a phone, but not when they name the other product.
        ("Smartphone A15 + Tablet 10 polegadas", "tablets", "phones"),
        ("Celular A15 e Galaxy Tab A9", "tablets", "phones"),
    ],
)
def test_two_main_products_of_different_niches_are_a_combo(
    title: str, niche: str, also: str
) -> None:
    assignment = COMBO.classify(title)
    assert (assignment.niche, assignment.also) == (niche, also)
    assert "combo" in assignment.reason


@pytest.mark.unit
@pytest.mark.parametrize(
    "title",
    [
        "Notebook com tablet",
        "Notebook e tablet de brinde",
        "Notebook + tablet grátis",
        "Notebook e tablet incluso",
        "Tablet incluso e notebook",
        "Suporte para notebook e tablet",
        "Suporte p/ notebook e tablet",
        "Notebook 2 em 1 e tablet",
        "Notebook e mouse",  # taken along, not gone out to buy
        "Notebook e mochila",
        "Limpador de notebook e tablet",
        "Capa tablet e notebook",
        "Tablet e capa de notebook",
        "Notebook e tablet cooler",
        "Smartphone e tablet carregador",
        "Notebook e laptop",
        "Notebook e tablet e celular",
        "Notebook, tablet",
        "Smartphone S24+ tablet",
    ],
)
def test_anything_less_clear_stays_in_one_niche(title: str) -> None:
    assert COMBO.classify(title).also is None


@pytest.mark.unit
def test_without_combo_keywords_nothing_is_a_combo() -> None:
    assert CLASSIFIER.classify("SSD e mouse").also is None


@pytest.mark.unit
def test_a_combo_keyword_must_be_a_keyword_of_the_niche() -> None:
    with pytest.raises(ValueError, match="combo_keywords"):
        Niche("tablets", "Tablets", ("tablet",), combo_keywords=("notebook",))


@pytest.mark.unit
def test_the_example_taxonomy_sees_the_owners_combo() -> None:
    assignment = load_config(EXAMPLES).niche_classifier().classify("Tablet e notebook")
    assert {assignment.niche, assignment.also} == {"tablets", "notebooks"}


@pytest.mark.unit
def test_a_suggestion_only_fills_an_uncategorized_assignment() -> None:
    known = frozenset({"hardware", "pets"})
    nothing = NicheAssignment(UNCATEGORIZED, "no niche rule matched")
    decided = NicheAssignment("pets", "matched 'gato'")
    assert fill_uncategorized(nothing, "hardware", known) == NicheAssignment(
        "hardware", "suggested by the source"
    )
    assert fill_uncategorized(decided, "hardware", known) is decided
    assert fill_uncategorized(nothing, "unknown", known) is nothing
    assert fill_uncategorized(nothing, None, known) is nothing
