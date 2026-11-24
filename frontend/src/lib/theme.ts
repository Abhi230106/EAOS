// Colour theme: "sand" (light, default) or "charcoal" (dark). Both use the same palette (D-23).
import { useEffect, useState } from 'react';

export type Theme = 'sand' | 'charcoal';
const KEY = 'eaos-theme';
const isTheme = (v: unknown): v is Theme => v === 'sand' || v === 'charcoal';

function initial(): Theme {
  const fromUrl = new URLSearchParams(window.location.search).get('theme');
  if (isTheme(fromUrl)) return fromUrl;
  try {
    const saved = window.localStorage.getItem(KEY);
    if (isTheme(saved)) return saved; // retired preview themes fall back to the default
  } catch { /* storage unavailable: use the default */ }
  return 'sand';
}

export function useTheme() {
  const [theme, setTheme] = useState<Theme>(initial);
  useEffect(() => {
    if (theme === 'sand') delete document.documentElement.dataset.theme; // defaults live in @theme
    else document.documentElement.dataset.theme = theme;
    try { window.localStorage.setItem(KEY, theme); } catch { /* ignore */ }
  }, [theme]);
  return { theme, setTheme };
}
