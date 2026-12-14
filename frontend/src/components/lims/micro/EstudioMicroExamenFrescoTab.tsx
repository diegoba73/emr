import React, { useMemo, useRef } from 'react';
import {
  Alert,
  Box,
  Button,
  CircularProgress,
  Stack,
  TextField,
  Typography,
} from '@mui/material';
import type { EstudioMicrobiologia } from '../../../types/lims';
import { updateEstudioMicrobiologia } from '../../../services/limsMicroApi';
import { useGuardadoEnterCampos } from './useGuardadoEnterCampos';
import {
  type ExamenFrescoMicro,
  normalizarExamenFresco,
  seccionesExamenDirecto,
  TITULO_APARTADO_UI,
} from '../../../utils/limsExamenFrescoMicro';
import {
  handleLimsEnterNext,
  LIMS_ENTER_FOCUS_ATTR,
} from '../../../utils/limsEnterFocusNext';

export interface EstudioMicroExamenFrescoTabProps {
  estudio: EstudioMicrobiologia;
  canOperate: boolean;
  onSaved: (estudio: EstudioMicrobiologia) => void;
}

const EstudioMicroExamenFrescoTab: React.FC<EstudioMicroExamenFrescoTabProps> = ({
  estudio,
  canOperate,
  onSaved,
}) => {
  const servidor = useMemo(
    () => normalizarExamenFresco(estudio.examen_fresco),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [estudio.id, estudio.updated_at, estudio.examen_fresco]
  );
  const { form, setCampo, confirmarCampo, guardarTodo, saving, autoGuardando, dirty } =
    useGuardadoEnterCampos<ExamenFrescoMicro>({
      servidor,
      servidorKey: `${estudio.id}:${estudio.updated_at ?? ''}:${JSON.stringify(estudio.examen_fresco ?? null)}`,
      guardar: (valor) => updateEstudioMicrobiologia(estudio.id, { examen_fresco: valor }),
      onSaved,
      mensajeOk: `${TITULO_APARTADO_UI} guardado.`,
      habilitado: canOperate,
    });
  const saveBtnRef = useRef<HTMLButtonElement>(null);

  const secciones = useMemo(() => seccionesExamenDirecto(estudio), [estudio.tipo_estudio]);
  const focusOrder = useMemo(
    () => secciones.flatMap((s) => s.campos.map((c) => c.codigo)),
    [secciones]
  );


  return (
    <Stack spacing={2}>
      <Alert severity="info" sx={{ py: 0.5 }}>
        <strong>{TITULO_APARTADO_UI}</strong> de la misma muestra del cultivo. Se informan por
        separado las técnicas cargadas (fresco, Gram, micológico con KOH u parasitológico). Solo
        figura en el informe lo que tenga datos.
      </Alert>

      {secciones.map((sec) => (
        <Box
          key={sec.tecnica}
          sx={{
            border: 1,
            borderColor: 'divider',
            borderRadius: 1,
            p: 2,
          }}
        >
          <Typography variant="subtitle2" sx={{ mb: 1.5 }}>
            {sec.tituloUi}
          </Typography>
          <Box
            sx={{
              display: 'grid',
              gridTemplateColumns: { xs: '1fr', sm: '1fr 1fr' },
              gap: 1.5,
            }}
          >
            {sec.campos.map((c) => {
              const fullWidth =
                sec.tecnica === 'gram' ||
                sec.tecnica === 'koh' ||
                c.codigo === 'EXF_PAR_MICRO' ||
                c.codigo === 'EXF_PAR_MACRO';
              const isSoloValor = sec.tecnica === 'gram' || sec.tecnica === 'koh';
              return (
                <TextField
                  key={c.codigo}
                  size="small"
                  label={isSoloValor ? 'Resultado' : c.label}
                  value={form[c.codigo] || ''}
                  onChange={(e) => setCampo(c.codigo, e.target.value)}
                  disabled={!canOperate || saving}
                  multiline={fullWidth}
                  minRows={fullWidth ? 2 : undefined}
                  placeholder={
                    sec.tecnica === 'koh'
                      ? 'p. ej. No se observan elementos fúngicos / Se observan hifas'
                      : sec.tecnica === 'gram'
                        ? 'p. ej. Bacilos Gram negativos / Cocos Gram positivos en racimos'
                        : undefined
                  }
                  onKeyDown={
                    canOperate
                      ? handleLimsEnterNext(focusOrder, c.codigo, {
                          onAfterLast: () => saveBtnRef.current?.focus(),
                          onConfirmar: () => confirmarCampo(c.codigo),
                        })
                      : undefined
                  }
                  inputProps={{ [LIMS_ENTER_FOCUS_ATTR]: c.codigo }}
                  helperText={
                    canOperate
                      ? fullWidth
                        ? 'Enter → siguiente · Shift+Enter → nueva línea'
                        : 'Enter → siguiente'
                      : undefined
                  }
                  sx={fullWidth ? { gridColumn: '1 / -1' } : undefined}
                />
              );
            })}
          </Box>
        </Box>
      ))}

      {canOperate && (
        <Box display="flex" justifyContent="flex-end" alignItems="center" gap={1}>
          {autoGuardando && (
            <Typography variant="caption" color="text.secondary" aria-live="polite">
              Guardando…
            </Typography>
          )}
          <Button
            ref={saveBtnRef}
            variant="contained"
            onClick={() => void guardarTodo()}
            disabled={saving || !dirty}
            startIcon={saving ? <CircularProgress size={16} color="inherit" /> : undefined}
          >
            Guardar examen directo
          </Button>
        </Box>
      )}
      {!canOperate && (
        <Typography variant="caption" color="text.secondary">
          Solo lectura: el estudio no admite edición técnica en este estado o rol.
        </Typography>
      )}
    </Stack>
  );
};

export default EstudioMicroExamenFrescoTab;
