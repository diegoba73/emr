import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Alert, Pressable, Switch, Text, View } from 'react-native';
import { useSession } from '../lib/session';
import { api } from '../lib/api';
import {
  Action,
  Card,
  colors,
  ErrorText,
  Field,
  Loading,
  Notice,
  Page,
  Pill,
  SectionLabel,
  Small,
  Title,
} from '../components/ui';
import {
  alternarDia,
  ANTICIPACION_MIN_DIAS_HABILES,
  claveSesion,
  ConfigServidor,
  DIAS_SEMANA,
  ErroresForm,
  filtrarObras,
  FormConsultas,
  formDesdeServidor,
  formVacio,
  hayErrores,
  importeLegible,
  LABEL_ANTICIPACION_DIAS,
  mensajeDeError,
  MSG_ANTICIPACION_DIAS,
  MSG_NO_ATIENDE,
  MSG_PILOTO_APAGADO,
  MSG_TRANSFERENCIA,
  nuevaClave,
  OpcionesServidor,
  parseImporte,
  payloadDesdeForm,
  puedeConfigurarConsultas,
  ReglaForm,
  resumenDias,
  secretariasDisponibles,
  URL_CONFIG,
  URL_OPCIONES,
  validarFormulario,
} from '../lib/turnoConfiguracion';

const SIN_ERRORES: ErroresForm = { campos: {}, reglas: {}, secretarias: {} };
const OPCIONES_VACIAS: OpcionesServidor = { obras_sociales: [], secretarias: [] };

function Interruptor({
  titulo,
  detalle,
  valor,
  onCambio,
  disabled,
}: {
  titulo: string;
  detalle?: string;
  valor: boolean;
  onCambio: (v: boolean) => void;
  disabled?: boolean;
}) {
  return (
    <View style={{ flexDirection: 'row', alignItems: 'center', gap: 12 }}>
      <View style={{ flex: 1, gap: 2 }}>
        <Text style={{ color: colors.ink, fontSize: 15, fontWeight: '700' }}>{titulo}</Text>
        {detalle ? <Small>{detalle}</Small> : null}
      </View>
      <Switch
        accessibilityLabel={titulo}
        value={valor}
        onValueChange={onCambio}
        disabled={disabled}
        trackColor={{ true: colors.primary, false: colors.border }}
        thumbColor="#fff"
      />
    </View>
  );
}

/**
 * Contenedor: el formulario se monta con `key` de clínica + sesión. Al cambiar de usuario,
 * de médico o de institución se desmonta (se descartan datos, esperas y respuestas
 * tardías) y se monta uno nuevo vacío: nunca se ven datos de otro médico.
 */
export default function ConfigurarConsultas() {
  const { user, clinic } = useSession();
  if (!puedeConfigurarConsultas(user)) {
    return (
      <Page>
        <Title>Consultas online</Title>
        <Notice tone="neutral">Esta configuración es solo para médicos con ficha profesional vinculada.</Notice>
      </Page>
    );
  }
  return <FormularioConsultas key={`${clinic?.code ?? ''}|${claveSesion(user)}`} />;
}

function FormularioConsultas() {
  // Vigente mientras este formulario (de esta sesión) esté montado.
  const montado = useRef(false);
  useEffect(() => {
    montado.current = true;
    return () => {
      montado.current = false;
    };
  }, []);

  const [form, setForm] = useState<FormConsultas>(formVacio);
  const [original, setOriginal] = useState('');
  const [opciones, setOpciones] = useState<OpcionesServidor>(OPCIONES_VACIAS);
  const [piloto, setPiloto] = useState(false);
  const [recarga, setRecarga] = useState(0);
  const [cargando, setCargando] = useState(true);
  const [guardando, setGuardando] = useState(false);
  const [error, setError] = useState('');
  const [conflicto, setConflicto] = useState(false);
  const [errores, setErrores] = useState<ErroresForm>(SIN_ERRORES);
  const [busquedas, setBusquedas] = useState<Record<string, string>>({});
  const [verCbu, setVerCbu] = useState(false);

  const aplicarServidor = useCallback((data: ConfigServidor) => {
    const f = formDesdeServidor(data);
    setForm(f);
    setOriginal(JSON.stringify(payloadDesdeForm(f)));
    setPiloto(data?.piloto_global_activo === true);
    setErrores(SIN_ERRORES);
    setConflicto(false);
  }, []);

  // Carga inicial y recargas: el estado solo cambia al llegar la respuesta, y una
  // respuesta de una carga anterior (o de un formulario desmontado) se descarta.
  useEffect(() => {
    let vigente = true;
    Promise.all([api<ConfigServidor>(URL_CONFIG), api<OpcionesServidor>(URL_OPCIONES)])
      .then(([cfg, opc]) => {
        if (!vigente) return;
        aplicarServidor(cfg);
        setOpciones({
          obras_sociales: Array.isArray(opc?.obras_sociales) ? opc.obras_sociales : [],
          secretarias: Array.isArray(opc?.secretarias) ? opc.secretarias : [],
        });
        setError('');
        setCargando(false);
      })
      .catch((e: unknown) => {
        if (!vigente) return;
        setError(mensajeDeError(e, 'cargar').mensaje);
        setCargando(false);
      });
    return () => {
      vigente = false;
    };
  }, [recarga, aplicarServidor]);

  const cargar = () => {
    setCargando(true);
    setError('');
    setRecarga((n) => n + 1);
  };

  const cambios = useMemo(
    () => Boolean(original) && JSON.stringify(payloadDesdeForm(form)) !== original,
    [form, original]
  );

  const set = <K extends keyof FormConsultas>(k: K, v: FormConsultas[K]) => setForm((f) => ({ ...f, [k]: v }));
  const setRegla = (clave: string, cambio: Partial<ReglaForm>) =>
    setForm((f) => ({ ...f, reglas: f.reglas.map((r) => (r.clave === clave ? { ...r, ...cambio } : r)) }));

  const recargar = () => {
    if (!cambios || conflicto) {
      cargar();
      return;
    }
    Alert.alert('Descartar cambios', 'Vas a perder los cambios que no guardaste.', [
      { text: 'Seguir editando', style: 'cancel' },
      { text: 'Descartar y recargar', style: 'destructive', onPress: cargar },
    ]);
  };

  const guardar = async () => {
    if (guardando) return;
    const v = validarFormulario(form);
    setErrores(v);
    setError('');
    if (hayErrores(v)) {
      setError('Revisá los datos marcados antes de guardar.');
      return;
    }
    setGuardando(true);
    try {
      const data = await api<ConfigServidor>(URL_CONFIG, 'PUT', payloadDesdeForm(form));
      // Sesión cambiada: este formulario ya se desmontó; no se toca el estado.
      if (!montado.current) return;
      aplicarServidor(data);
      Alert.alert('Listo', 'La configuración quedó guardada.');
    } catch (e) {
      if (!montado.current) return;
      const m = mensajeDeError(e);
      setConflicto(m.conflicto);
      setErrores({ ...SIN_ERRORES, campos: m.campos });
      setError(m.mensaje);
    } finally {
      if (montado.current) setGuardando(false);
    }
  };

  if (cargando && !original) {
    return (
      <Page>
        <Title>Consultas online</Title>
        <Loading />
      </Page>
    );
  }

  const importe = parseImporte(form.importe);
  const disponibles = secretariasDisponibles(opciones.secretarias, form.secretarias);
  const bloqueado = guardando || cargando;
  const cbuVisible = verCbu || !form.cbu;

  return (
    <Page>
      <Title>Consultas online</Title>
      <Small>
        Definí si los pacientes pueden sacar consultas online con vos, qué días, con cuánta anticipación y a qué
        valor. La consulta online siempre es particular.
      </Small>

      {!piloto ? <Notice tone="warn" title="Todavía no está activa">{MSG_PILOTO_APAGADO}</Notice> : null}
      {conflicto ? (
        <Notice tone="warn" title="Hay una versión más nueva">
          <View style={{ gap: 8 }}>
            <Text style={{ color: colors.ink, fontSize: 14 }}>
              Se guardaron cambios desde otro dispositivo. Recargá para ver la configuración actual; lo que editaste acá no se guardó.
            </Text>
            <Action title="Recargar" variant="secondary" disabled={bloqueado} onPress={cargar} />
          </View>
        </Notice>
      ) : null}
      <ErrorText text={error} />

      <SectionLabel>Habilitación</SectionLabel>
      <Card>
        <Interruptor
          titulo="Aceptar consultas online"
          detalle={form.habilitada ? 'Los pacientes podrán sacarla cuando la institución la active.' : 'Apagada: nadie puede sacarla.'}
          valor={form.habilitada}
          onCambio={(v) => set('habilitada', v)}
          disabled={bloqueado}
        />
        <Interruptor
          titulo="Todos los días"
          detalle={resumenDias(form)}
          valor={form.todos_los_dias}
          onCambio={(v) => set('todos_los_dias', v)}
          disabled={bloqueado}
        />
        {!form.todos_los_dias ? (
          <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
            {DIAS_SEMANA.map((d) => {
              const on = form.dias_semana.includes(d.valor);
              return (
                <Pressable
                  key={d.valor}
                  accessibilityRole="checkbox"
                  accessibilityLabel={d.largo}
                  accessibilityState={{ checked: on, disabled: bloqueado }}
                  disabled={bloqueado}
                  onPress={() => set('dias_semana', alternarDia(form.dias_semana, d.valor))}
                  style={{
                    paddingVertical: 8,
                    paddingHorizontal: 12,
                    borderRadius: 999,
                    borderWidth: 1,
                    borderColor: on ? colors.primary : colors.border,
                    backgroundColor: on ? colors.primarySoft : colors.surface,
                  }}
                >
                  <Text style={{ color: on ? colors.primaryDark : colors.muted, fontWeight: '700' }}>{d.corto}</Text>
                </Pressable>
              );
            })}
          </View>
        ) : null}
        <ErrorText text={errores.campos.dias_semana || ''} />
      </Card>

      <SectionLabel>Valor y anticipación</SectionLabel>
      <Card>
        <Field
          label="Valor total de la consulta (ARS)"
          value={form.importe}
          onChangeText={(t) => set('importe', t)}
          keyboardType="decimal-pad"
          placeholder="Por ejemplo 20.000"
          editable={!bloqueado}
          error={errores.campos.importe}
          hint={importe ? `El paciente paga ${importeLegible(importe)} en total.` : 'Tarifa particular que paga el paciente.'}
        />
        <Field
          label={LABEL_ANTICIPACION_DIAS}
          value={form.anticipacion}
          onChangeText={(t) => set('anticipacion', t)}
          keyboardType="number-pad"
          placeholder={String(ANTICIPACION_MIN_DIAS_HABILES)}
          editable={!bloqueado}
          error={errores.campos.anticipacion}
          hint={`${MSG_ANTICIPACION_DIAS}. Podés pedir más días para tener tiempo de verificar la transferencia.`}
        />
        {form.anticipacion.trim() !== String(ANTICIPACION_MIN_DIAS_HABILES) && !bloqueado ? (
          <Action
            title="Volver al mínimo (2 días hábiles)"
            onPress={() => set('anticipacion', String(ANTICIPACION_MIN_DIAS_HABILES))}
            variant="secondary"
          />
        ) : null}
      </Card>

      <SectionLabel>Cuenta para transferencias</SectionLabel>
      <Card>
        <Small>{MSG_TRANSFERENCIA}</Small>
        <Field
          label="Titular de la cuenta"
          value={form.cbu_titular}
          onChangeText={(t) => set('cbu_titular', t)}
          autoCapitalize="words"
          maxLength={120}
          editable={!bloqueado}
          error={errores.campos.cbu_titular}
        />
        <Field
          label="CBU (22 dígitos)"
          value={cbuVisible ? form.cbu : `•••• ${form.cbu.slice(-4)}`}
          onChangeText={(t) => set('cbu', t)}
          onFocus={() => setVerCbu(true)}
          keyboardType="number-pad"
          maxLength={40}
          autoCorrect={false}
          editable={!bloqueado}
          error={errores.campos.cbu}
          hint="Podés escribirlo con espacios o guiones."
        />
        {form.cbu ? (
          <Action
            title={verCbu ? 'Ocultar CBU' : 'Mostrar CBU'}
            variant="ghost"
            onPress={() => setVerCbu((v) => !v)}
          />
        ) : null}
      </Card>

      <SectionLabel>Obras sociales y planes</SectionLabel>
      <Card>
        <Small>
          Podés fijar un precio final especial (menor o igual al valor de la consulta) para una obra social o un plan, o
          marcar que no la atendés. Plan vacío = todos los planes de esa obra social.
        </Small>
        {form.reglas.length === 0 ? <Small>No cargaste reglas: todos pagan la tarifa particular.</Small> : null}
        {form.reglas.map((r) => {
          const busqueda = busquedas[r.clave] ?? '';
          const coincidencias = r.obra_social_id ? [] : filtrarObras(opciones.obras_sociales, busqueda);
          return (
            <View
              key={r.clave}
              style={{ gap: 10, borderTopWidth: 1, borderTopColor: colors.border, paddingTop: 12 }}
            >
              {r.obra_social_id ? (
                <View style={{ flexDirection: 'row', alignItems: 'center', gap: 8 }}>
                  <Text style={{ flex: 1, color: colors.ink, fontSize: 16, fontWeight: '700' }}>{r.obra_social_nombre}</Text>
                  <Action
                    title="Cambiar"
                    variant="ghost"
                    disabled={bloqueado}
                    onPress={() => setRegla(r.clave, { obra_social_id: null, obra_social_nombre: '' })}
                  />
                </View>
              ) : (
                <>
                  <Field
                    label="Obra social"
                    value={busqueda}
                    onChangeText={(t) => setBusquedas((b) => ({ ...b, [r.clave]: t }))}
                    placeholder="Escribí para buscar"
                    editable={!bloqueado}
                  />
                  {coincidencias.map((o) => (
                    <Action
                      key={o.id}
                      title={o.nombre}
                      variant="secondary"
                      disabled={bloqueado}
                      onPress={() => {
                        setRegla(r.clave, { obra_social_id: o.id, obra_social_nombre: o.nombre });
                        setBusquedas((b) => ({ ...b, [r.clave]: '' }));
                      }}
                    />
                  ))}
                  {busqueda.trim() && !coincidencias.length ? <Small>No hay obras sociales activas con ese nombre.</Small> : null}
                </>
              )}
              <Field
                label="Plan (opcional)"
                value={r.plan}
                onChangeText={(t) => setRegla(r.clave, { plan: t })}
                placeholder="Vacío = todos los planes"
                autoCapitalize="characters"
                maxLength={80}
                editable={!bloqueado}
              />
              <Interruptor
                titulo="No atiendo esta obra social o plan"
                valor={r.no_atiende}
                onCambio={(v) => setRegla(r.clave, { no_atiende: v, precio: v ? '' : r.precio })}
                disabled={bloqueado}
              />
              {r.no_atiende ? (
                <Notice tone="info">{MSG_NO_ATIENDE}</Notice>
              ) : (
                <Field
                  label="Precio final especial (ARS)"
                  value={r.precio}
                  onChangeText={(t) => setRegla(r.clave, { precio: t })}
                  keyboardType="decimal-pad"
                  placeholder={importe ? `Hasta ${importeLegible(importe)}` : 'Primero indicá el valor de la consulta'}
                  editable={!bloqueado}
                />
              )}
              <ErrorText text={errores.reglas[r.clave] || ''} />
              <Action
                title="Quitar regla"
                variant="danger"
                disabled={bloqueado}
                onPress={() => setForm((f) => ({ ...f, reglas: f.reglas.filter((x) => x.clave !== r.clave) }))}
              />
            </View>
          );
        })}
        <Action
          title="Agregar regla"
          icon="＋"
          variant="secondary"
          disabled={bloqueado}
          onPress={() =>
            setForm((f) => ({
              ...f,
              reglas: [
                ...f.reglas,
                { clave: nuevaClave(), obra_social_id: null, obra_social_nombre: '', plan: '', no_atiende: false, precio: '' },
              ],
            }))
          }
        />
      </Card>

      <SectionLabel>Secretarías</SectionLabel>
      <Card>
        <Small>
          Las secretarías asignadas acompañan tus consultas online. Ver totales y hacer cierres son permisos separados y
          empiezan apagados.
        </Small>
        {form.secretarias.length === 0 ? <Small>No asignaste secretarías.</Small> : null}
        {form.secretarias.map((sec) => (
          <View
            key={sec.usuario_id}
            style={{ gap: 10, borderTopWidth: 1, borderTopColor: colors.border, paddingTop: 12 }}
          >
            <View style={{ flexDirection: 'row', alignItems: 'center', gap: 8 }}>
              <Text style={{ flex: 1, color: colors.ink, fontSize: 16, fontWeight: '700' }}>{sec.nombre}</Text>
              {!sec.vigente ? <Pill label="No disponible" tone="warn" /> : null}
            </View>
            {!sec.vigente ? (
              <Small>Ya no está disponible para tus sedes: no recibe avisos ni permisos. Podés quitarla.</Small>
            ) : null}
            <Interruptor
              titulo="Puede ver totales"
              valor={sec.puede_ver_totales}
              disabled={bloqueado}
              onCambio={(v) =>
                setForm((f) => ({
                  ...f,
                  secretarias: f.secretarias.map((x) => (x.usuario_id === sec.usuario_id ? { ...x, puede_ver_totales: v } : x)),
                }))
              }
            />
            <Interruptor
              titulo="Puede hacer cierres"
              valor={sec.puede_hacer_cierres}
              disabled={bloqueado}
              onCambio={(v) =>
                setForm((f) => ({
                  ...f,
                  secretarias: f.secretarias.map((x) => (x.usuario_id === sec.usuario_id ? { ...x, puede_hacer_cierres: v } : x)),
                }))
              }
            />
            <ErrorText text={errores.secretarias[sec.usuario_id] || ''} />
            <Action
              title="Quitar secretaría"
              variant="danger"
              disabled={bloqueado}
              onPress={() =>
                setForm((f) => ({ ...f, secretarias: f.secretarias.filter((x) => x.usuario_id !== sec.usuario_id) }))
              }
            />
          </View>
        ))}
        {disponibles.length ? (
          <View style={{ gap: 8 }}>
            <Small>Agregar:</Small>
            {disponibles.map((o) => (
              <Action
                key={o.id}
                title={o.nombre}
                icon="＋"
                variant="secondary"
                disabled={bloqueado}
                onPress={() =>
                  setForm((f) => ({
                    ...f,
                    secretarias: [
                      ...f.secretarias,
                      { usuario_id: o.id, nombre: o.nombre, puede_ver_totales: false, puede_hacer_cierres: false, vigente: true },
                    ],
                  }))
                }
              />
            ))}
          </View>
        ) : form.secretarias.length === 0 ? (
          <Small>No hay secretarías disponibles para tus sedes.</Small>
        ) : null}
      </Card>

      <Action
        title={guardando ? 'Guardando…' : 'Guardar cambios'}
        disabled={bloqueado || conflicto || !cambios}
        onPress={() => void guardar()}
      />
      <Action
        title={cargando ? 'Recargando…' : 'Recargar'}
        variant="ghost"
        disabled={bloqueado}
        onPress={recargar}
      />
      {!cambios && !conflicto ? <Small>No hay cambios sin guardar.</Small> : null}
    </Page>
  );
}
