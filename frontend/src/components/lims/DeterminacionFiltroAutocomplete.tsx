import React, { useEffect, useState } from 'react';
import { Autocomplete, CircularProgress, TextField } from '@mui/material';
import { listPanelesLims, listTiposExamenLims } from '../../services/limsApi';

export type DeterminacionFiltro = {
  tipo: 'examen' | 'panel';
  id: number;
  codigo: string;
  nombre: string;
};

export function labelDeterminacion(d: DeterminacionFiltro): string {
  const base = d.codigo ? `${d.nombre} (${d.codigo})` : d.nombre;
  return d.tipo === 'panel' ? `Panel: ${base}` : base;
}

const MIN_CHARS = 2;
const MAX_OPCIONES = 40;

interface DeterminacionFiltroAutocompleteProps {
  value: DeterminacionFiltro | null;
  onChange: (value: DeterminacionFiltro | null) => void;
  disabled?: boolean;
}

/** Ensayos y paneles del catálogo (incluye inactivos: órdenes históricas). */
const DeterminacionFiltroAutocomplete: React.FC<DeterminacionFiltroAutocompleteProps> = ({
  value,
  onChange,
  disabled = false,
}) => {
  const [input, setInput] = useState('');
  const [opciones, setOpciones] = useState<DeterminacionFiltro[]>([]);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    const q = input.trim();
    if (q.length < MIN_CHARS || (value && q === labelDeterminacion(value))) {
      setOpciones([]);
      setLoading(false);
      return;
    }
    let cancelled = false;
    setLoading(true);
    const t = window.setTimeout(() => {
      Promise.all([
        listTiposExamenLims({ search: q }).catch(() => []),
        listPanelesLims({ search: q }).catch(() => []),
      ]).then(([examenes, paneles]) => {
        if (cancelled) return;
        setOpciones([
          ...paneles.map((p) => ({ tipo: 'panel' as const, id: p.id, codigo: p.codigo, nombre: p.nombre })),
          ...examenes.map((e) => ({ tipo: 'examen' as const, id: e.id, codigo: e.codigo, nombre: e.nombre })),
        ].slice(0, MAX_OPCIONES));
        setLoading(false);
      });
    }, 300);
    return () => {
      cancelled = true;
      window.clearTimeout(t);
    };
  }, [input, value]);

  return (
    <Autocomplete
      size="small"
      sx={{ minWidth: 240, flex: '1 1 220px' }}
      value={value}
      onChange={(_e, v) => onChange(v)}
      inputValue={input}
      onInputChange={(_e, v) => setInput(v)}
      options={value && !opciones.some((o) => o.tipo === value.tipo && o.id === value.id)
        ? [value, ...opciones]
        : opciones}
      filterOptions={(x) => x}
      getOptionLabel={labelDeterminacion}
      isOptionEqualToValue={(a, b) => a.tipo === b.tipo && a.id === b.id}
      groupBy={(o) => (o.tipo === 'panel' ? 'Paneles' : 'Ensayos')}
      loading={loading}
      disabled={disabled}
      noOptionsText={input.trim().length < MIN_CHARS ? 'Escribí al menos 2 letras' : 'Sin coincidencias'}
      loadingText="Buscando…"
      renderInput={(params) => (
        <TextField
          {...params}
          label="Determinación"
          placeholder="Glucosa, TSH, hemograma…"
          helperText="Ensayo o panel incluido en la orden"
          inputProps={{ ...params.inputProps, 'aria-label': 'Filtrar por determinación' }}
          InputProps={{
            ...params.InputProps,
            endAdornment: (
              <>
                {loading ? <CircularProgress color="inherit" size={16} /> : null}
                {params.InputProps.endAdornment}
              </>
            ),
          }}
        />
      )}
    />
  );
};

export default DeterminacionFiltroAutocomplete;
