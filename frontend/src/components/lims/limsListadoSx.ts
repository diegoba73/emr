import { alpha, type SxProps, type Theme } from '@mui/material/styles';

/** Pestañas tipo «pill» sin indicador (selector de días / vistas en listados LIMS). */
export const limsPillTabsSx: SxProps<Theme> = {
  minHeight: 38,
  minWidth: 0,
  '& .MuiTabs-indicator': { display: 'none' },
  '& .MuiTab-root': {
    minHeight: 36,
    minWidth: 0,
    px: 1.25,
    py: 0.5,
    mr: 0.25,
    borderRadius: '8px',
    textTransform: 'none',
    fontSize: '0.875rem',
    fontWeight: 500,
    color: 'text.secondary',
  },
  '& .MuiTab-root.Mui-selected': {
    color: 'primary.main',
    fontWeight: 700,
    bgcolor: (t: Theme) => alpha(t.palette.primary.main, t.palette.mode === 'dark' ? 0.2 : 0.1),
  },
  '& .MuiTab-root.Mui-focusVisible': {
    outline: (t: Theme) => `2px solid ${t.palette.primary.main}`,
    outlineOffset: -2,
  },
};
