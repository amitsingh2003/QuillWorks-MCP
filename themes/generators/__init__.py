"""Public adapter surface for theme generators.

This package centralizes the runtime generator functions used by creative
themes. It re-exports the concrete engines and provides a small registry that
chooses the right generator for a theme family or explicit generator hint.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Optional

from themes.generators.geometry_engine import generate_warli_svg
from themes.generators.layout_engine import generate_antidesign_html
from themes.generators.lsystem_engine import generate_kolam_svg
from themes.generators.physics_engine import generate_batik_svg
from themes.generators.quantization_engine import generate_heatmap_svg
from themes.generators.shader_engine import generate_holographic_shader
from themes.generators.svg_algorithms import get_generator as _get_category_generator


@dataclass(frozen=True)
class GeneratorSpec:
	"""Metadata describing a resolved algorithmic generator."""

	name: str
	output_kind: str
	generator: Callable[[], str]


_THEME_GENERATOR_REGISTRY: dict[str, GeneratorSpec] = {
	"warli": GeneratorSpec("warli", "svg", generate_warli_svg),
	"madhubani": GeneratorSpec("madhubani", "svg", generate_kolam_svg),
	"pichwai": GeneratorSpec("pichwai", "svg", generate_kolam_svg),
	"gond": GeneratorSpec("gond", "svg", generate_warli_svg),
	"tanjore": GeneratorSpec("tanjore", "svg", generate_warli_svg),
	"mughal": GeneratorSpec("mughal", "svg", generate_kolam_svg),
	"kalamkari": GeneratorSpec("kalamkari", "svg", generate_kolam_svg),
	"pattachitra": GeneratorSpec("pattachitra", "svg", generate_kolam_svg),
	"phad": GeneratorSpec("phad", "svg", generate_warli_svg),
	"rogan": GeneratorSpec("rogan", "svg", generate_batik_svg),
	"blueprint": GeneratorSpec("blueprint", "svg", generate_heatmap_svg),
	"glassmorphism": GeneratorSpec("glassmorphism", "html", generate_holographic_shader),
	"holographic": GeneratorSpec("holographic", "html", generate_holographic_shader),
	"memphis": GeneratorSpec("memphis", "html", generate_antidesign_html),
	"anti_design": GeneratorSpec("anti_design", "html", generate_antidesign_html),
}


def get_generator(category: str, params: dict):
	"""Backward-compatible category generator helper."""

	return _get_category_generator(category, params)


def get_registered_generator(theme_name: str) -> Optional[GeneratorSpec]:
	"""Return the explicit generator registered for a theme name."""

	if not theme_name:
		return None
	key = theme_name.strip().lower().replace(" ", "_")
	return _THEME_GENERATOR_REGISTRY.get(key)


def _with_category_fallback(
	primary: Callable[[], str],
	category: str,
	params: dict,
	theme_name: str,
) -> Callable[[], str]:
	"""Wrap a theme-specific generator with a safe category fallback."""

	fallback = _get_category_generator(category, params)

	def _wrapped() -> str:
		try:
			result = primary()
			if not isinstance(result, str) or not result.strip():
				raise ValueError("generator returned empty output")
			return result
		except Exception as exc:
			logger.warning(
				"Generator for theme '%s' failed; using category fallback '%s': %s",
				theme_name,
				category,
				exc,
			)
			return fallback()

	return _wrapped


def build_generator(
	theme_name: str,
	category: str,
	params: dict,
	generator_hint: Optional[str] = None,
) -> Callable[[], str]:
	"""Resolve the best generator for a theme.

	Priority order:
	1. Explicit generator hint when present in the registry.
	2. Theme-name-specific registry entry.
	3. Generic category-based fallback used by the existing system.
	"""

	if generator_hint:
		explicit = get_registered_generator(generator_hint)
		if explicit is not None:
			return _with_category_fallback(explicit.generator, category, params, generator_hint)

	by_theme = get_registered_generator(theme_name)
	if by_theme is not None:
		return _with_category_fallback(by_theme.generator, category, params, theme_name)

	return get_generator(category, params)


def get_generator_metadata(theme_name: str) -> Optional[GeneratorSpec]:
	"""Return metadata for a known theme generator."""

	return get_registered_generator(theme_name)

