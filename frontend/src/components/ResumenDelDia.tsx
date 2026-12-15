import React, { useEffect, useMemo, useState } from 'react';
import { Box, Button, Card, Chip, Typography } from '@mui/material';
import { useNavigate } from 'react-router-dom';
import { useData } from '../contexts/DataContext';
import { countSolicitudesExamen } from '../services/limsApi';
import { countEstudiosMicrobiologia } from '../services/limsMicroApi';
import type { Turno } from '../types';
import { canAccessLimsPendientes } from '../utils/limsAccess';
import { canAccessPortal } from '../utils/permissions';
import { canAccessTurnosAgenda } from '../utils/turnoPermissions';

const MAX_TURNOS = 6;

/** Turnos reservados o confirmados de hoy que todavía no terminaron, por hora. */
export function turnosPorAtenderHoy(turnos: Turno[], ahora: Date): Turno[] {
  return turnos
    .filter((t) => {
      if (t.estado !== 'RESERVADO' && t.estado !== 'CONFIRMADO') return false;
      const inicio = new Date(t.fecha_hora_inicio);
      const fin = t.fecha_hora_fin ? new Date(t.fecha_hora_fin) : inicio;
      return inicio.toDateString() === ahora.toDateString() && fin >= ahora;
    })
    .sort((a, b) => +new Date(a.fecha_hora_inicio) - +new Date(b.fecha_hora_inicio));
}

const hora = (iso: string) =>
  new Date(iso).toLocaleTimeString('es-AR', { hour: '2-digit', minute: '2-digit', hour12: false });

const Tarjeta: React.FC<{
  titulo: string;
  accion: string;
  onAccion: () => void;
  children: React.ReactNode;
}> = ({ titulo, accion, onAccion, children }) => (
  <Card component="section" aria-label={titulo} sx={{ p: 2, minWidth: 0 }}>
    <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 1 }}>
      <Typography component="h3" sx={{ fontSize: '0.9375rem', fontWeight: 600, flex: 1 }}>
        {titulo}
      </Typography>
      <Button size="small" onClick={onAccion}>
        {accion}
      </Button>
    </Box>
    {children}
  </Card>
);

/** Panorama del día en el inicio del personal. Cada bloque respeta el acceso del rol. */
const ResumenDelDia: React.FC = () => {
  const { currentUser, turnos, loading } = useData();
  const navigate = useNavigate();
  const esPaciente = canAccessPortal(currentUser);
  const verAgenda = !esPaciente && canAccessTurnosAgenda(currentUser);
  const verLab = !esPaciente && canAccessLimsPendientes(currentUser);
  const [pendientes, setPendientes] = useState<number | 'error' | null>(null);

  useEffect(() => {
    if (!verLab) return undefined;
    const ctrl = new AbortController();
    // Mismo criterio que la pantalla Pendientes («Para hoy»), solo el total.
    const filtro = { estado: 'PENDIENTE', vista_extraccion: 'hoy' } as const;
    Promise.all([
      countSolicitudesExamen(filtro, ctrl.signal),
      countEstudiosMicrobiologia(filtro, ctrl.signal),
    ])
      .then(([lab, micro]) => {
        if (!ctrl.signal.aborted) setPendientes(lab + micro);
      })
      .catch(() => {
        if (!ctrl.signal.aborted) setPendientes('error');
      });
    return () => ctrl.abort();
  }, [verLab]);

  const porAtender = useMemo(() => turnosPorAtenderHoy(turnos ?? [], new Date()), [turnos]);

  if (!verAgenda && !verLab) return null;

  return (
    <Box sx={{ mt: 3 }}>
      <Typography
        component="h2"
        sx={{ fontSize: '1rem', fontWeight: 600, mb: 1.25, color: 'text.secondary' }}
      >
        Hoy
      </Typography>
      <Box
        sx={{
          display: 'grid',
          gap: 1.5,
          alignItems: 'start',
          gridTemplateColumns: { xs: 'minmax(0, 1fr)', md: verAgenda && verLab ? '2fr 1fr' : 'minmax(0, 1fr)' },
        }}
      >
        {verAgenda && (
          <Tarjeta titulo="Próximos turnos" accion="Ver calendario" onAccion={() => navigate('/turnos')}>
            {porAtender.length === 0 ? (
              <Typography variant="body2" color="text.secondary">
                {loading?.turnos ? 'Cargando turnos…' : 'No quedan turnos para hoy.'}
              </Typography>
            ) : (
              <Box component="ul" sx={{ listStyle: 'none', m: 0, p: 0 }}>
                {porAtender.slice(0, MAX_TURNOS).map((t) => (
                  <Box
                    component="li"
                    key={t.id}
                    sx={{
                      display: 'flex',
                      alignItems: 'center',
                      gap: 1.5,
                      py: 0.75,
                      borderTop: 1,
                      borderColor: 'divider',
                    }}
                  >
                    <Typography
                      variant="body2"
                      sx={{ fontWeight: 600, fontVariantNumeric: 'tabular-nums', flexShrink: 0 }}
                    >
                      {hora(t.fecha_hora_inicio)}
                    </Typography>
                    <Box sx={{ minWidth: 0, flex: 1 }}>
                      <Typography variant="body2" noWrap>
                        {t.paciente ? `${t.paciente.apellido}, ${t.paciente.nombre}` : 'Sin paciente'}
                      </Typography>
                      {t.recurso?.nombre ? (
                        <Typography variant="caption" color="text.secondary" noWrap component="div">
                          {t.recurso.nombre}
                        </Typography>
                      ) : null}
                    </Box>
                    <Chip
                      size="small"
                      variant="outlined"
                      color={t.estado === 'CONFIRMADO' ? 'success' : 'warning'}
                      label={t.estado === 'CONFIRMADO' ? 'Confirmado' : 'Reservado'}
                    />
                  </Box>
                ))}
              </Box>
            )}
            {porAtender.length > MAX_TURNOS && (
              <Typography variant="caption" color="text.secondary">
                y {porAtender.length - MAX_TURNOS} más
              </Typography>
            )}
          </Tarjeta>
        )}
        {verLab && (
          <Tarjeta
            titulo="Laboratorio para hoy"
            accion="Ver pendientes"
            onAccion={() => navigate('/laboratorio/pendientes')}
          >
            {typeof pendientes === 'number' ? (
              <Box sx={{ display: 'flex', alignItems: 'baseline', gap: 1 }}>
                <Typography
                  component="span"
                  color="primary.main"
                  sx={{ fontSize: '2rem', fontWeight: 700, lineHeight: 1.1 }}
                >
                  {pendientes}
                </Typography>
                <Typography variant="body2" color="text.secondary">
                  {pendientes === 1 ? 'pedido pendiente' : 'pedidos pendientes'}
                </Typography>
              </Box>
            ) : (
              <Typography variant="body2" color="text.secondary">
                {pendientes === 'error' ? 'No se pudo consultar el total.' : 'Consultando…'}
              </Typography>
            )}
          </Tarjeta>
        )}
      </Box>
    </Box>
  );
};

export default ResumenDelDia;
