import { alpha, createTheme, Theme } from '@mui/material/styles';
import type {} from '@mui/material/Chip';

declare module '@mui/material/styles' {
  interface Palette {
    enProceso: Palette['primary'];
  }
  interface PaletteOptions {
    enProceso?: PaletteOptions['primary'];
  }
}

declare module '@mui/material/Chip' {
  interface ChipPropsColorOverrides {
    enProceso: true;
  }
}

/**
 * Tokens visuales «Clinical Minimal» de Synesis (claro/oscuro).
 * Sobrio, de densidad operativa; el acento petróleo identifica selección y foco.
 */
export interface ClinicalTokens {
  text: string;
  textSecondary: string;
  background: string;
  paper: string;
  border: string;
  line: string;
  accent: string;
  accentHover: string;
  accentContrast: string;
  selection: string;
  hover: string;
  tableHead: string;
  focusRing: string;
}

export const CLINICAL_TOKENS: Record<'light' | 'dark', ClinicalTokens> = {
  light: {
    text: '#142d34',
    textSecondary: '#50666e',
    background: '#f4f7f8',
    paper: '#ffffff',
    border: '#dce5e7',
    line: '#e8eef0',
    accent: '#006e65',
    accentHover: '#00574f',
    accentContrast: '#ffffff',
    selection: '#eef9f6',
    hover: '#f6f9fa',
    tableHead: '#f8fafb',
    focusRing: alpha('#006e65', 0.45),
  },
  dark: {
    text: '#edf8f8',
    textSecondary: '#a6bcc1',
    background: '#0b171b',
    paper: '#142328',
    border: '#31464d',
    line: '#31464d',
    accent: '#68dfcd',
    accentHover: '#8ae8da',
    accentContrast: '#06201d',
    selection: alpha('#68dfcd', 0.14),
    hover: alpha('#edf8f8', 0.05),
    tableHead: '#172a30',
    focusRing: alpha('#68dfcd', 0.55),
  },
};

export const APP_FONT_FAMILY = '"Inter", "Segoe UI", "Roboto", "Helvetica", "Arial", sans-serif';

/**
 * Tema de aplicación (claro/oscuro). Mantiene colores semánticos con contraste suficiente
 * (errores, alertas y resaltados clínicos) y ajusta densidad de controles y tablas.
 */
export function buildAppTheme(mode: 'light' | 'dark'): Theme {
  const t = CLINICAL_TOKENS[mode];
  const light = mode === 'light';

  const base = createTheme({
    palette: {
      mode,
      primary: { main: t.accent, dark: t.accentHover, light: light ? '#2f8c83' : '#9aeee1', contrastText: t.accentContrast },
      secondary: light
        ? { main: '#3f5f6b', light: '#6b8791', dark: '#2a434c', contrastText: '#ffffff' }
        : { main: '#9cc3cc', light: '#bcd8de', dark: '#76a1ab', contrastText: '#0b171b' },
      error: light ? { main: '#b42318', light: '#d9534a', dark: '#8a1a12' } : { main: '#f97066', light: '#fda29b', dark: '#d92d20' },
      warning: light ? { main: '#b54708', light: '#dc6803', dark: '#93370d' } : { main: '#fdb022', light: '#fec84b', dark: '#dc6803' },
      success: light ? { main: '#067647', light: '#17b26a', dark: '#085d3a' } : { main: '#47cd89', light: '#75e0a7', dark: '#17b26a' },
      info: light ? { main: '#1f5f8b', light: '#3b82b5', dark: '#164a6d' } : { main: '#7cc4fa', light: '#a6d8fc', dark: '#4ea8e9' },
      // Estado «En proceso»: violeta, para no confundirse con el verde de «Finalizado».
      enProceso: light
        ? { main: '#6941c6', light: '#9e77ed', dark: '#53389e', contrastText: '#ffffff' }
        : { main: '#b692f6', light: '#d6bbfb', dark: '#9e77ed', contrastText: '#1d1033' },
      background: { default: t.background, paper: t.paper },
      text: { primary: t.text, secondary: t.textSecondary },
      divider: t.border,
      action: {
        hover: t.hover,
        selected: t.selection,
        focus: alpha(t.accent, 0.12),
      },
    },
    typography: {
      fontFamily: APP_FONT_FAMILY,
      fontSize: 14,
      h1: { fontSize: '2.25rem', fontWeight: 600, lineHeight: 1.2 },
      h2: { fontSize: '2rem', fontWeight: 600, lineHeight: 1.2 },
      h3: { fontSize: '1.75rem', fontWeight: 600, lineHeight: 1.25 },
      h4: { fontSize: '1.5625rem', fontWeight: 600, lineHeight: 1.25, letterSpacing: '-0.01em' },
      h5: { fontSize: '1.25rem', fontWeight: 600, lineHeight: 1.3 },
      h6: { fontSize: '1.0625rem', fontWeight: 600, lineHeight: 1.35 },
      subtitle1: { fontSize: '0.9375rem', fontWeight: 500 },
      subtitle2: { fontSize: '0.8125rem', fontWeight: 600 },
      body1: { fontSize: '0.9375rem' },
      body2: { fontSize: '0.875rem' },
      caption: { fontSize: '0.75rem' },
      button: { fontWeight: 600, textTransform: 'none' },
    },
    shape: {
      borderRadius: 12,
    },
  });

  const focusVisible = {
    outline: `2px solid ${t.focusRing}`,
    outlineOffset: 2,
  };

  return createTheme(base, {
    components: {
      MuiCssBaseline: {
        styleOverrides: {
          body: {
            backgroundColor: t.background,
            color: t.text,
            fontFamily: APP_FONT_FAMILY,
          },
          '@media print': {
            body: { backgroundColor: '#ffffff', color: '#000000' },
          },
        },
      },
      MuiButtonBase: {
        styleOverrides: {
          root: { '&.Mui-focusVisible': focusVisible },
        },
      },
      MuiButton: {
        defaultProps: { disableElevation: true },
        styleOverrides: {
          root: {
            textTransform: 'none',
            fontWeight: 600,
            borderRadius: 8,
            minHeight: 36,
            paddingInline: 14,
          },
          sizeSmall: { minHeight: 32, paddingInline: 10, fontSize: '0.8125rem' },
          sizeLarge: { minHeight: 42, paddingInline: 18 },
          outlined: {
            borderColor: t.border,
            '&:hover': { borderColor: alpha(t.accent, 0.5), backgroundColor: t.hover },
          },
          outlinedInherit: { borderColor: t.border },
        },
      },
      MuiIconButton: {
        styleOverrides: {
          root: { borderRadius: 8 },
        },
      },
      MuiToggleButton: {
        styleOverrides: {
          root: {
            textTransform: 'none',
            fontWeight: 500,
            borderColor: t.border,
            '&.Mui-selected': { backgroundColor: t.selection, color: t.accent },
          },
        },
      },
      MuiPaper: {
        styleOverrides: {
          root: { backgroundImage: 'none' },
          rounded: { borderRadius: 12 },
          outlined: { borderColor: t.border },
          elevation1: {
            boxShadow: light ? '0 1px 2px rgba(20,45,52,0.06)' : '0 1px 2px rgba(0,0,0,0.4)',
          },
        },
      },
      MuiCard: {
        styleOverrides: {
          root: {
            borderRadius: 12,
            border: `1px solid ${t.border}`,
            boxShadow: light ? '0 1px 2px rgba(20,45,52,0.05)' : 'none',
          },
        },
      },
      MuiCardHeader: {
        styleOverrides: {
          root: { padding: '14px 18px' },
          title: { fontSize: '1rem', fontWeight: 600 },
        },
      },
      MuiCardContent: {
        styleOverrides: {
          root: { padding: 18, '&:last-child': { paddingBottom: 18 } },
        },
      },
      MuiAppBar: {
        styleOverrides: {
          root: { backgroundImage: 'none' },
        },
      },
      MuiDrawer: {
        styleOverrides: {
          paper: { backgroundImage: 'none', borderColor: t.border },
        },
      },
      MuiDialog: {
        styleOverrides: {
          paper: { borderRadius: 12, backgroundImage: 'none' },
        },
      },
      MuiDialogTitle: {
        styleOverrides: {
          root: { fontSize: '1.125rem', fontWeight: 600, padding: '16px 20px' },
        },
      },
      MuiDialogContent: {
        styleOverrides: {
          root: { padding: '12px 20px' },
        },
      },
      MuiDialogActions: {
        styleOverrides: {
          root: { padding: '12px 20px', gap: 8 },
        },
      },
      MuiTableContainer: {
        styleOverrides: {
          root: { borderRadius: 12 },
        },
      },
      MuiTableCell: {
        styleOverrides: {
          root: {
            borderBottom: `1px solid ${t.line}`,
            fontSize: '0.875rem',
            padding: '10px 14px',
          },
          head: {
            fontSize: '0.78125rem',
            fontWeight: 600,
            color: t.textSecondary,
            backgroundColor: t.tableHead,
            lineHeight: 1.4,
          },
          sizeSmall: { padding: '6px 12px' },
          stickyHeader: { backgroundColor: t.tableHead },
        },
      },
      MuiTableRow: {
        styleOverrides: {
          root: {
            '&.MuiTableRow-hover:hover': { backgroundColor: t.hover },
            '&.Mui-selected, &.Mui-selected:hover': { backgroundColor: t.selection },
          },
        },
      },
      MuiTablePagination: {
        // Textos en español por defecto; las props explícitas de cada pantalla tienen prioridad.
        defaultProps: {
          labelRowsPerPage: 'Filas por página:',
          labelDisplayedRows: ({ from, to, count }: { from: number; to: number; count: number }) =>
            `${from}–${to} de ${count !== -1 ? count : `más de ${to}`}`,
          getItemAriaLabel: (type: 'first' | 'last' | 'next' | 'previous') =>
            ({
              first: 'Ir a la primera página',
              last: 'Ir a la última página',
              next: 'Ir a la página siguiente',
              previous: 'Ir a la página anterior',
            })[type],
        },
        styleOverrides: {
          root: { fontSize: '0.8125rem', borderTop: `1px solid ${t.line}` },
          selectLabel: { fontSize: '0.8125rem' },
          displayedRows: { fontSize: '0.8125rem' },
        },
      },
      MuiPaginationItem: {
        styleOverrides: {
          root: {
            borderRadius: 8,
            '&.Mui-selected': { backgroundColor: t.selection, color: t.accent, fontWeight: 600 },
          },
        },
      },
      MuiTextField: {
        defaultProps: { size: 'small' },
      },
      MuiFormControl: {
        defaultProps: { size: 'small' },
      },
      MuiAutocomplete: {
        defaultProps: { size: 'small' },
        styleOverrides: {
          paper: { borderRadius: 10, border: `1px solid ${t.border}` },
          listbox: { fontSize: '0.875rem' },
        },
      },
      MuiOutlinedInput: {
        styleOverrides: {
          root: {
            borderRadius: 8,
            backgroundColor: t.paper,
            '& .MuiOutlinedInput-notchedOutline': { borderColor: t.border },
            '&:hover:not(.Mui-disabled):not(.Mui-error) .MuiOutlinedInput-notchedOutline': {
              borderColor: alpha(t.text, 0.35),
            },
            '&.Mui-focused:not(.Mui-error) .MuiOutlinedInput-notchedOutline': {
              borderColor: t.accent,
              boxShadow: `0 0 0 3px ${alpha(t.accent, light ? 0.12 : 0.2)}`,
            },
          },
          input: { fontSize: '0.875rem' },
        },
      },
      MuiInputLabel: {
        styleOverrides: {
          root: { fontSize: '0.875rem' },
        },
      },
      MuiFormHelperText: {
        styleOverrides: {
          root: { fontSize: '0.75rem', marginLeft: 2 },
        },
      },
      MuiChip: {
        styleOverrides: {
          root: { borderRadius: 8, fontWeight: 500, fontSize: '0.8125rem' },
          sizeSmall: { height: 24, fontSize: '0.75rem' },
          outlined: { borderColor: t.border },
        },
      },
      MuiTabs: {
        styleOverrides: {
          root: { minHeight: 44 },
          indicator: { height: 2, borderRadius: '2px 2px 0 0' },
        },
      },
      MuiTab: {
        styleOverrides: {
          root: {
            textTransform: 'none',
            minHeight: 44,
            fontWeight: 500,
            fontSize: '0.875rem',
            paddingInline: 14,
            '&.Mui-selected': { fontWeight: 600 },
          },
        },
      },
      MuiAlert: {
        styleOverrides: {
          root: ({ ownerState }: { ownerState: { variant?: string; color?: string; severity?: string } }) => {
            const key = (ownerState.color || ownerState.severity || 'success') as
              | 'success'
              | 'info'
              | 'warning'
              | 'error';
            const semantic = base.palette[key] ?? base.palette.info;
            return {
              borderRadius: 10,
              fontSize: '0.875rem',
              ...(ownerState.variant === 'standard' || !ownerState.variant
                ? { border: `1px solid ${alpha(semantic.main, 0.28)}` }
                : {}),
            };
          },
        },
      },
      MuiTooltip: {
        styleOverrides: {
          tooltip: {
            backgroundColor: light ? '#142d34' : '#edf8f8',
            color: light ? '#ffffff' : '#0b171b',
            fontSize: '0.75rem',
            fontWeight: 500,
            borderRadius: 6,
            padding: '6px 10px',
          },
          arrow: { color: light ? '#142d34' : '#edf8f8' },
        },
      },
      MuiMenu: {
        styleOverrides: {
          paper: {
            borderRadius: 12,
            border: `1px solid ${t.border}`,
            boxShadow: light ? '0 8px 24px rgba(20,45,52,0.12)' : '0 8px 24px rgba(0,0,0,0.5)',
          },
          list: { padding: 6 },
        },
      },
      MuiPopover: {
        styleOverrides: {
          paper: { borderRadius: 12 },
        },
      },
      MuiMenuItem: {
        styleOverrides: {
          root: {
            fontSize: '0.875rem',
            minHeight: 38,
            borderRadius: 8,
            '&.Mui-selected': {
              backgroundColor: t.selection,
              color: t.accent,
              fontWeight: 600,
              '& .MuiListItemIcon-root': { color: t.accent },
            },
            '&.Mui-selected:hover': { backgroundColor: t.selection },
          },
        },
      },
      MuiListItemButton: {
        styleOverrides: {
          root: {
            borderRadius: 8,
            '&.Mui-selected': {
              backgroundColor: t.selection,
              color: t.accent,
              '& .MuiListItemIcon-root': { color: t.accent },
            },
            '&.Mui-selected:hover': { backgroundColor: t.selection },
          },
        },
      },
      MuiListItemIcon: {
        styleOverrides: {
          root: { minWidth: 36 },
        },
      },
      MuiListSubheader: {
        styleOverrides: {
          root: {
            fontSize: '0.75rem',
            fontWeight: 600,
            lineHeight: '28px',
            color: t.textSecondary,
            backgroundColor: 'transparent',
          },
        },
      },
      MuiDivider: {
        styleOverrides: {
          root: { borderColor: t.border },
        },
      },
      MuiAccordion: {
        styleOverrides: {
          root: {
            border: `1px solid ${t.border}`,
            boxShadow: 'none',
            '&::before': { display: 'none' },
          },
        },
      },
      MuiLink: {
        styleOverrides: {
          root: { '&.Mui-focusVisible, &:focus-visible': focusVisible },
        },
      },
    },
  });
}

export function authPageGradient(mode: 'light' | 'dark'): string {
  return mode === 'light'
    ? 'linear-gradient(135deg, #006e65 0%, #0f3d44 100%)'
    : 'linear-gradient(135deg, #0b171b 0%, #142328 100%)';
}

// El fondo crece con el formulario para poder alcanzar ambos extremos en horizontal.
export const authPageSx = (mode: 'light' | 'dark') => ({
  minHeight: '100vh',
  '@supports (height: 100dvh)': { minHeight: '100dvh' },
  position: 'relative',
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'center',
  background: authPageGradient(mode),
  px: { xs: 0, sm: 2 },
  pt: { xs: 7.5, md: 2 },
  pb: 2,
});

export const authThemeToggleSx = {
  position: { xs: 'absolute', md: 'fixed' },
  top: 8,
  right: 16,
  zIndex: 1,
  '& .MuiIconButton-root': { minWidth: 44, minHeight: 44 },
};
