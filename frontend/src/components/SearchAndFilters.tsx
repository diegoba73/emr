import React from 'react';
import {
  Box,
  Paper,
  TextField,
  Button,
  FormControl,
  InputLabel,
  Select,
  MenuItem,
  Chip,
  Typography,
  IconButton,
  Tooltip,
  InputAdornment,
} from '@mui/material';
import {
  Search,
  Refresh,
  Add,
  FilterList,
  Clear,
} from '@mui/icons-material';
import { surfaceSx } from './common/pageLayoutSx';

export interface FilterOption {
  value: string;
  label: string;
}

export interface SearchAndFiltersProps {
  // Búsqueda
  searchTerm: string;
  onSearchChange: (value: string) => void;
  searchPlaceholder?: string;

  // Filtros
  filters?: {
    [key: string]: {
      value: string;
      options: FilterOption[];
      label: string;
      onChange: (value: string) => void;
    };
  };

  // Acciones
  onRefresh?: () => void;
  onAdd?: () => void;
  addButtonText?: string;

  // Información de resultados
  totalItems?: number;
  filteredItems?: number;

  // Personalización
  showResultsInfo?: boolean;
  showFilters?: boolean;
  compact?: boolean;
}

/**
 * Barra de búsqueda + filtros + acciones de listados EMR.
 * Los controles envuelven (sin overflow que recorte la etiqueta flotante «Buscar»)
 * y en teléfono las acciones pasan a una fila propia a ancho completo.
 */
const SearchAndFilters: React.FC<SearchAndFiltersProps> = ({
  searchTerm,
  onSearchChange,
  searchPlaceholder = "Buscar...",
  filters = {},
  onRefresh,
  onAdd,
  addButtonText = "Nuevo",
  totalItems,
  filteredItems,
  showResultsInfo = true,
  showFilters = true,
  compact = false,
}) => {
  const hasActiveFilters = Object.values(filters).some(filter => filter.value !== '');
  const hasSearch = searchTerm.trim() !== '';
  const hasFilters = showFilters && Object.keys(filters).length > 0;

  const handleClearAll = () => {
    onSearchChange('');
    Object.values(filters).forEach(filter => {
      filter.onChange('');
    });
  };

  return (
    <Paper
      variant="outlined"
      data-testid="search-and-filters"
      sx={{ ...surfaceSx, p: compact ? 1.25 : { xs: 1.25, sm: 1.5 }, mb: 2 }}
    >
      <Box
        sx={{
          display: 'flex',
          gap: 1.5,
          alignItems: 'center',
          flexWrap: 'wrap',
        }}
      >
        {/* Búsqueda: ocupa el espacio disponible */}
        <TextField
          size="small"
          label="Buscar"
          placeholder={searchPlaceholder}
          value={searchTerm}
          onChange={(e) => onSearchChange(e.target.value)}
          InputProps={{
            startAdornment: (
              <InputAdornment position="start">
                <Search fontSize="small" sx={{ color: 'text.secondary' }} />
              </InputAdornment>
            ),
          }}
          sx={{ flex: '1 1 260px', minWidth: { xs: '100%', sm: 240 }, maxWidth: { md: 520 } }}
        />

        {/* Filtros */}
        {hasFilters && (
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, flexWrap: 'wrap', flex: '0 1 auto' }}>
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
              <FilterList sx={{ color: 'text.secondary', fontSize: 18 }} />
              <Typography variant="body2" color="text.secondary">
                Filtros:
              </Typography>
            </Box>
            {Object.entries(filters).map(([key, filter]) => (
              <FormControl key={key} size="small" sx={{ minWidth: 160 }}>
                <InputLabel>{filter.label}</InputLabel>
                <Select
                  value={filter.value}
                  label={filter.label}
                  onChange={(e) => filter.onChange(e.target.value)}
                >
                  <MenuItem value="">Todos</MenuItem>
                  {filter.options.map((option) => (
                    <MenuItem key={option.value} value={option.value}>
                      {option.label}
                    </MenuItem>
                  ))}
                </Select>
              </FormControl>
            ))}
          </Box>
        )}

        {/* Espaciador (solo cuando hay lugar en la misma fila) */}
        <Box sx={{ flexGrow: 1, display: { xs: 'none', sm: 'block' } }} />

        {/* Acciones */}
        <Box
          sx={{
            display: 'flex',
            gap: 1,
            alignItems: 'center',
            flexWrap: 'wrap',
            width: { xs: '100%', sm: 'auto' },
            '& > .MuiButton-root': { flex: { xs: '1 1 auto', sm: '0 0 auto' }, whiteSpace: 'nowrap' },
          }}
        >
          {(hasActiveFilters || hasSearch) && (
            <Tooltip title="Limpiar todos los filtros">
              <IconButton
                size="small"
                onClick={handleClearAll}
                aria-label="Limpiar todos los filtros"
                sx={{ border: 1, borderColor: 'divider', width: 36, height: 36 }}
              >
                <Clear fontSize="small" />
              </IconButton>
            </Tooltip>
          )}

          {onRefresh && (
            <Button
              variant="outlined"
              color="primary"
              startIcon={<Refresh />}
              onClick={onRefresh}
            >
              Actualizar
            </Button>
          )}

          {onAdd && (
            <Button
              variant="contained"
              color="primary"
              startIcon={<Add />}
              onClick={onAdd}
            >
              {addButtonText}
            </Button>
          )}
        </Box>
      </Box>

      {/* Información de Resultados */}
      {showResultsInfo && (totalItems !== undefined || filteredItems !== undefined) && (
        <Box sx={{ mt: 1, display: 'flex', alignItems: 'center', gap: 1, flexWrap: 'wrap' }}>
          <Typography variant="caption" color="text.secondary" aria-live="polite">
            Mostrando {filteredItems || 0} de {totalItems || 0} elementos
          </Typography>

          {(hasSearch || hasActiveFilters) && (
            <Chip
              label="Filtros activos"
              size="small"
              color="primary"
              variant="outlined"
              sx={{ height: 20, fontSize: '0.6875rem' }}
            />
          )}
        </Box>
      )}
    </Paper>
  );
};

export default SearchAndFilters;
