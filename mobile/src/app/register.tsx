import React, { useEffect, useMemo, useState } from 'react';
import { KeyboardAvoidingView, Platform, Pressable, Text, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { router } from 'expo-router';
import { api } from '../lib/api';
import { ApiError } from '../lib/client';
import { useSession } from '../lib/session';
import {
  Action,
  Body,
  Card,
  colors,
  ErrorText,
  Field,
  Notice,
  OptionCard,
  Page,
  SectionLabel,
  Small,
  Title,
} from '../components/ui';
import { formatFechaInput, fechaInputAIso } from '../utils/dateFieldFormat';

type ObraSocial = { id: number; codigo: string; nombre: string };
type Errores = Partial<Record<string, string>>;

const normalizar = (t: string) => t.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();

function validarPassword(password: string, dni: string): string {
  if (password.length < 8) return 'Usá al menos 8 caracteres.';
  if (/^\d+$/.test(password)) return 'No puede ser solo números: combiná letras y números.';
  if (dni && password.includes(dni)) return 'No uses tu DNI como contraseña.';
  return '';
}

export default function Register() {
  const { login } = useSession();
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [password2, setPassword2] = useState('');
  const [verPassword, setVerPassword] = useState(false);
  const [nombre, setNombre] = useState('');
  const [apellido, setApellido] = useState('');
  const [dni, setDni] = useState('');
  const [telefono, setTelefono] = useState('');
  const [fechaNacimiento, setFechaNacimiento] = useState('');
  const [tieneObraSocial, setTieneObraSocial] = useState<boolean | null>(null);
  const [obraSocial, setObraSocial] = useState<ObraSocial | null>(null);
  const [busquedaOs, setBusquedaOs] = useState('');
  const [numeroAfiliado, setNumeroAfiliado] = useState('');
  const [plan, setPlan] = useState('');
  const [obras, setObras] = useState<ObraSocial[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [errores, setErrores] = useState<Errores>({});
  const [ok, setOk] = useState(false);

  useEffect(() => {
    void api<ObraSocial[]>('/obras-sociales/')
      .then((rows) => setObras(Array.isArray(rows) ? rows : []))
      .catch(() => setObras([]));
  }, []);

  const particular = obras.find((o) => o.codigo === 'PARTICULAR');
  const obrasConCobertura = useMemo(() => obras.filter((o) => o.codigo !== 'PARTICULAR'), [obras]);
  const sugerencias = useMemo(() => {
    const q = normalizar(busquedaOs.trim());
    if (!q) return [];
    return obrasConCobertura.filter((o) => normalizar(`${o.nombre} ${o.codigo}`).includes(q)).slice(0, 6);
  }, [busquedaOs, obrasConCobertura]);

  const limpiarError = (campo: string) => {
    setError('');
    setErrores((prev) => (prev[campo] ? { ...prev, [campo]: undefined } : prev));
  };

  const validar = (): Errores => {
    const e: Errores = {};
    if (!nombre.trim()) e.nombre = 'Ingresá tu nombre.';
    if (!apellido.trim()) e.apellido = 'Ingresá tu apellido.';
    if (!/^\d{6,9}$/.test(dni.trim())) e.dni = 'Ingresá el DNI sin puntos (solo números).';
    const iso = fechaInputAIso(fechaNacimiento);
    if (!iso) e.fecha_nacimiento = 'Escribí la fecha como DD/MM/AAAA (ej.: 15/03/1980).';
    if (telefono.replace(/\D/g, '').length < 8) e.telefono = 'Ingresá un teléfono con código de área.';
    if (!/^\S+@\S+\.\S+$/.test(email.trim())) e.email = 'Ingresá un email válido.';
    const p = validarPassword(password, dni.trim());
    if (p) e.password = p;
    else if (password !== password2) e.password2 = 'Las contraseñas no coinciden.';
    if (tieneObraSocial === null) e.cobertura = 'Indicá si tenés obra social.';
    if (tieneObraSocial) {
      if (!obraSocial) e.obra_social = 'Buscá y elegí tu obra social.';
      if (!numeroAfiliado.trim()) e.numero_afiliado = 'Ingresá tu número de afiliado.';
      if (!plan.trim()) e.plan = 'Ingresá tu plan.';
    }
    return e;
  };

  const submit = async () => {
    if (busy) return;
    setError('');
    const e = validar();
    setErrores(e);
    if (Object.values(e).some(Boolean)) return;
    const os = tieneObraSocial ? obraSocial : particular;
    setBusy(true);
    try {
      const body: Record<string, unknown> = {
        email: email.trim(),
        password,
        nombre: nombre.trim(),
        apellido: apellido.trim(),
        dni: dni.trim(),
        telefono: telefono.trim(),
        fecha_nacimiento: fechaInputAIso(fechaNacimiento),
        obra_social: os ? String(os.id) : 'PARTICULAR',
      };
      if (os) body.obra_social_id = os.id;
      if (tieneObraSocial) {
        body.numero_afiliado = numeroAfiliado.trim();
        body.plan = plan.trim();
      }
      await api('/auth/register/', 'POST', body);
      try {
        await login(dni.trim(), password);
      } catch {
        setOk(true);
      }
    } catch (err) {
      if (err instanceof ApiError && Object.keys(err.fields).length) {
        const campos: Errores = { ...err.fields };
        if (campos.obra_social_id) campos.obra_social = campos.obra_social_id;
        setErrores(campos);
      }
      setError(err instanceof Error ? err.message : 'No se pudo completar el registro.');
    } finally {
      setBusy(false);
    }
  };

  if (ok) {
    return (
      <SafeAreaView style={{ flex: 1, backgroundColor: colors.bg }}>
        <Page>
          <Title>¡Cuenta creada!</Title>
          <Body>Ya podés ingresar con tu DNI y la contraseña que elegiste.</Body>
          <Action title="Ir a ingresar" onPress={() => router.replace('/login')} />
        </Page>
      </SafeAreaView>
    );
  }

  return (
    <SafeAreaView edges={['bottom']} style={{ flex: 1, backgroundColor: colors.bg }}>
      <KeyboardAvoidingView behavior={Platform.OS === 'ios' ? 'padding' : undefined} style={{ flex: 1 }}>
        <Page>
          <View style={{ gap: 6 }}>
            <Title>Creá tu cuenta</Title>
            <Body>Vas a poder sacar turnos, ver tus resultados y avisar cuando llegás a la clínica.</Body>
          </View>
          <Notice tone="info" title="¿Ya te atendiste en la clínica?">
            Si ya tenés ficha, no hace falta crear una cuenta nueva: pedí en secretaría que activen tu acceso a la app.
          </Notice>

          <SectionLabel>Tus datos</SectionLabel>
          <Card>
            <Field label="Nombre" value={nombre} error={errores.nombre} autoComplete="given-name" editable={!busy}
              onChangeText={(v) => { setNombre(v); limpiarError('nombre'); }} />
            <Field label="Apellido" value={apellido} error={errores.apellido} autoComplete="family-name" editable={!busy}
              onChangeText={(v) => { setApellido(v); limpiarError('apellido'); }} />
            <Field label="DNI" value={dni} error={errores.dni} hint="Sin puntos. Lo vas a usar para ingresar."
              keyboardType="number-pad" maxLength={9} editable={!busy}
              onChangeText={(v) => { setDni(v.replace(/\D/g, '')); limpiarError('dni'); }} />
            <Field label="Fecha de nacimiento" placeholder="DD/MM/AAAA" value={fechaNacimiento}
              error={errores.fecha_nacimiento} keyboardType="number-pad" maxLength={10} editable={!busy}
              onChangeText={(v) => { setFechaNacimiento(formatFechaInput(v)); limpiarError('fecha_nacimiento'); }} />
            <Field label="Teléfono celular" placeholder="Ej.: 280 4123456" value={telefono} error={errores.telefono}
              keyboardType="phone-pad" autoComplete="tel" editable={!busy}
              onChangeText={(v) => { setTelefono(v); limpiarError('telefono'); }} />
          </Card>

          <SectionLabel>Datos de acceso</SectionLabel>
          <Card>
            <Field label="Email" value={email} error={errores.email} keyboardType="email-address"
              autoCapitalize="none" autoComplete="email" autoCorrect={false} editable={!busy}
              onChangeText={(v) => { setEmail(v); limpiarError('email'); }} />
            <Field label="Contraseña" value={password} error={errores.password}
              hint="Mínimo 8 caracteres, con letras y números. No uses tu DNI."
              secureTextEntry={!verPassword} autoCapitalize="none" autoComplete="new-password" editable={!busy}
              onChangeText={(v) => { setPassword(v); limpiarError('password'); }} />
            <Field label="Repetí la contraseña" value={password2} error={errores.password2}
              secureTextEntry={!verPassword} autoCapitalize="none" editable={!busy}
              onChangeText={(v) => { setPassword2(v); limpiarError('password2'); }} />
            <Pressable accessibilityRole="checkbox" accessibilityState={{ checked: verPassword }}
              onPress={() => setVerPassword((v) => !v)} style={{ paddingVertical: 4 }}>
              <Text style={{ color: colors.primary, fontWeight: '600' }}>
                {verPassword ? 'Ocultar contraseña' : 'Mostrar contraseña'}
              </Text>
            </Pressable>
          </Card>

          <SectionLabel>Cobertura</SectionLabel>
          <Card>
            <Small>¿Tenés obra social o prepaga?</Small>
            <OptionCard title="No, me atiendo como particular" selected={tieneObraSocial === false} disabled={busy}
              onPress={() => { setTieneObraSocial(false); limpiarError('cobertura'); }} />
            <OptionCard title="Sí, tengo obra social" selected={tieneObraSocial === true} disabled={busy}
              onPress={() => { setTieneObraSocial(true); limpiarError('cobertura'); }} />
            {errores.cobertura ? <Text style={{ color: colors.danger, fontSize: 13 }}>{errores.cobertura}</Text> : null}
            {tieneObraSocial && (
              <>
                {obraSocial ? (
                  <View style={{ flexDirection: 'row', alignItems: 'center', gap: 10, padding: 12, borderRadius: 12, backgroundColor: colors.primarySoft }}>
                    <Text style={{ flex: 1, color: colors.ink, fontWeight: '700', fontSize: 16 }}>{obraSocial.nombre}</Text>
                    <Pressable accessibilityRole="button" onPress={() => { setObraSocial(null); setBusquedaOs(''); }}>
                      <Text style={{ color: colors.primary, fontWeight: '700' }}>Cambiar</Text>
                    </Pressable>
                  </View>
                ) : (
                  <>
                    <Field label="Obra social" placeholder="Escribí para buscar (ej.: OSDE)" value={busquedaOs}
                      error={errores.obra_social} autoCorrect={false} editable={!busy}
                      onChangeText={(v) => { setBusquedaOs(v); limpiarError('obra_social'); }} />
                    {sugerencias.map((o) => (
                      <Pressable key={o.id} accessibilityRole="button" onPress={() => { setObraSocial(o); limpiarError('obra_social'); }}
                        style={({ pressed }) => ({ padding: 12, borderRadius: 10, borderWidth: 1, borderColor: colors.border, backgroundColor: pressed ? colors.primarySoft : '#fff' })}>
                        <Text style={{ color: colors.ink, fontSize: 16 }}>{o.nombre}</Text>
                      </Pressable>
                    ))}
                    {busquedaOs.trim() && !sugerencias.length ? (
                      <Small>No la encontramos. Si no figura, registrate como particular y pedí en secretaría que la carguen.</Small>
                    ) : null}
                  </>
                )}
                <Field label="Número de afiliado" value={numeroAfiliado} error={errores.numero_afiliado}
                  autoCapitalize="none" editable={!busy}
                  onChangeText={(v) => { setNumeroAfiliado(v); limpiarError('numero_afiliado'); }} />
                <Field label="Plan" placeholder="Ej.: 210, Plan 1000" value={plan} error={errores.plan} editable={!busy}
                  onChangeText={(v) => { setPlan(v); limpiarError('plan'); }} />
              </>
            )}
          </Card>

          <ErrorText
            text={error || (Object.values(errores).some(Boolean) ? 'Revisá los campos marcados en rojo.' : '')}
          />
          <Action title={busy ? 'Creando cuenta…' : 'Crear cuenta'} disabled={busy} onPress={() => void submit()} />
          <Action variant="ghost" title="Ya tengo cuenta, quiero ingresar" disabled={busy} onPress={() => router.back()} />
        </Page>
      </KeyboardAvoidingView>
    </SafeAreaView>
  );
}
