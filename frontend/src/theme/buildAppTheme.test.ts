import fs from 'fs';
import path from 'path';
import { authPageGradient, buildAppTheme, CLINICAL_TOKENS } from './buildAppTheme';

type AnyRecord = Record<string, any>;

function overrides(theme: AnyRecord, name: string): AnyRecord {
  return theme.components?.[name]?.styleOverrides ?? {};
}

describe('buildAppTheme — Clinical Minimal', () => {
  it('modo claro usa los tokens aprobados', () => {
    const t = buildAppTheme('light');
    expect(t.palette.mode).toBe('light');
    expect(t.palette.primary.main).toBe('#006e65');
    expect(t.palette.primary.contrastText).toBe('#ffffff');
    expect(t.palette.text.primary).toBe('#142d34');
    expect(t.palette.text.secondary).toBe('#50666e');
    expect(t.palette.background.default).toBe('#f4f7f8');
    expect(t.palette.background.paper).toBe('#ffffff');
    expect(t.palette.divider).toBe('#dce5e7');
    expect(t.palette.action.selected).toBe('#eef9f6');
    expect(CLINICAL_TOKENS.light.line).toBe('#e8eef0');
  });

  it('modo oscuro usa base, papel, texto, líneas y acento legibles', () => {
    const t = buildAppTheme('dark');
    expect(t.palette.mode).toBe('dark');
    expect(t.palette.background.default).toBe('#0b171b');
    expect(t.palette.background.paper).toBe('#142328');
    expect(t.palette.text.primary).toBe('#edf8f8');
    expect(t.palette.divider).toBe('#31464d');
    expect(t.palette.primary.main).toBe('#68dfcd');
    // Texto oscuro sobre acento claro (contraste).
    expect(t.palette.primary.contrastText).toBe('#06201d');
  });

  it('conserva colores semánticos distintos para resaltados clínicos', () => {
    (['light', 'dark'] as const).forEach((mode) => {
      const t = buildAppTheme(mode);
      const set = new Set([t.palette.error.main, t.palette.warning.main, t.palette.success.main, t.palette.info.main]);
      expect(set.size).toBe(4);
      expect(t.palette.error.main).not.toBe(t.palette.primary.main);
    });
  });

  it('tipografía Inter / Segoe UI, títulos 24–26 px semibold y cuerpo compacto', () => {
    const t = buildAppTheme('light');
    expect(t.typography.fontFamily).toMatch(/^"Inter", "Segoe UI"/);
    const h4px = parseFloat(String(t.typography.h4.fontSize)) * 16;
    expect(h4px).toBeGreaterThanOrEqual(24);
    expect(h4px).toBeLessThanOrEqual(26);
    expect(t.typography.h4.fontWeight).toBe(600);
    expect(t.typography.body2.fontSize).toBe('0.875rem');
    expect(t.typography.button.textTransform).toBe('none');
  });

  it('controles: botones 8 px y 36 px, campos compactos (small), superficies 12 px', () => {
    const t = buildAppTheme('light') as AnyRecord;
    expect(overrides(t, 'MuiButton').root).toMatchObject({ borderRadius: 8, minHeight: 36, textTransform: 'none' });
    expect(t.components.MuiButton.defaultProps).toMatchObject({ disableElevation: true });
    expect(t.components.MuiTextField.defaultProps).toMatchObject({ size: 'small' });
    expect(t.components.MuiAutocomplete.defaultProps).toMatchObject({ size: 'small' });
    expect(overrides(t, 'MuiOutlinedInput').root).toMatchObject({ borderRadius: 8 });
    expect(overrides(t, 'MuiCard').root).toMatchObject({ borderRadius: 12 });
    expect(overrides(t, 'MuiDialog').paper).toMatchObject({ borderRadius: 12 });
    expect(t.shape.borderRadius).toBe(12);
  });

  it('tablas: encabezado sutil 12–13 px y filas 14 px con hover y selección', () => {
    const t = buildAppTheme('light') as AnyRecord;
    const cell = overrides(t, 'MuiTableCell');
    const headPx = parseFloat(cell.head.fontSize) * 16;
    expect(headPx).toBeGreaterThanOrEqual(12);
    expect(headPx).toBeLessThanOrEqual(13);
    expect(cell.head.fontWeight).toBe(600);
    expect(cell.head.color).toBe('#50666e');
    expect(parseFloat(cell.root.fontSize) * 16).toBe(14);
    expect(cell.root.borderBottom).toContain('#e8eef0');
    const row = overrides(t, 'MuiTableRow').root;
    expect(row['&.MuiTableRow-hover:hover']).toBeDefined();
    expect(row['&.Mui-selected, &.Mui-selected:hover'].backgroundColor).toBe('#eef9f6');
  });

  it('foco visible en elementos interactivos', () => {
    const t = buildAppTheme('light') as AnyRecord;
    const focus = overrides(t, 'MuiButtonBase').root['&.Mui-focusVisible'];
    expect(focus.outline).toMatch(/^2px solid/);
  });

  it('selección de menús y listas en petróleo sobre fondo suave', () => {
    const t = buildAppTheme('light') as AnyRecord;
    const sel = overrides(t, 'MuiMenuItem').root['&.Mui-selected'];
    expect(sel).toMatchObject({ backgroundColor: '#eef9f6', color: '#006e65' });
    expect(overrides(t, 'MuiListItemButton').root['&.Mui-selected'].color).toBe('#006e65');
  });

  it('gradiente de acceso alineado a la identidad petróleo', () => {
    expect(authPageGradient('light')).toContain('#006e65');
    expect(authPageGradient('dark')).toContain('#0b171b');
  });
});

describe('CSS global sin overrides destructivos', () => {
  const read = (file: string) => fs.readFileSync(path.join(__dirname, '..', file), 'utf8');

  it.each(['App.css', 'index.css'])('%s no fuerza componentes MUI con !important ni transiciones universales', (file) => {
    const css = read(file);
    expect(css).not.toMatch(/\.Mui[A-Za-z]+-root[^{]*\{[^}]*!important/);
    expect(css).not.toMatch(/(^|\n)\s*\*\s*\{[^}]*transition/);
  });

  it('App.css no reserva el margen del sidebar lateral', () => {
    const css = read('App.css');
    expect(css).not.toMatch(/margin-left:\s*2[68]0px/);
  });
});
