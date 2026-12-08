import ClinicIdentity from './ClinicIdentity';
import React, { PropsWithChildren, useState } from 'react';
import {
  ActivityIndicator,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  View,
  TextInput,
  TextInputProps,
} from 'react-native';

export const colors = {
  bg: '#f3f7f9',
  surface: '#ffffff',
  ink: '#12324a',
  primary: '#087e8b',
  primaryDark: '#05636d',
  primarySoft: '#e3f3f4',
  muted: '#5b7685',
  border: '#dbe6eb',
  danger: '#b42335',
  dangerSoft: '#fdecee',
  warn: '#8a5a00',
  warnSoft: '#fff5dc',
  success: '#1d7348',
  successSoft: '#e5f4ea',
};

export type Tone = 'info' | 'success' | 'warn' | 'danger' | 'neutral';

const toneColors: Record<Tone, { fg: string; bg: string }> = {
  info: { fg: colors.primaryDark, bg: colors.primarySoft },
  success: { fg: colors.success, bg: colors.successSoft },
  warn: { fg: colors.warn, bg: colors.warnSoft },
  danger: { fg: colors.danger, bg: colors.dangerSoft },
  neutral: { fg: colors.muted, bg: '#edf2f5' },
};

export function Page({
  children,
  showClinic = true,
  compactClinic = true,
}: PropsWithChildren<{ showClinic?: boolean; compactClinic?: boolean }>) {
  return (
    <ScrollView
      style={{ flex: 1, backgroundColor: colors.bg }}
      contentContainerStyle={s.page}
      keyboardShouldPersistTaps="handled"
    >
      {showClinic ? <ClinicIdentity compact={compactClinic} /> : null}
      {children}
    </ScrollView>
  );
}

export function Card({
  children,
  tone = 'default',
}: PropsWithChildren<{ tone?: 'default' | 'alive' | 'past' | 'hero' }>) {
  return (
    <View
      style={[
        s.card,
        tone === 'alive' && s.cardAlive,
        tone === 'past' && s.cardPast,
        tone === 'hero' && s.cardHero,
      ]}
    >
      {children}
    </View>
  );
}

export function Title({ children }: PropsWithChildren) {
  return (
    <Text accessibilityRole="header" style={s.title}>
      {children}
    </Text>
  );
}
export function Subtitle({ children }: PropsWithChildren) {
  return <Text style={s.subtitle}>{children}</Text>;
}
export function Body({ children }: PropsWithChildren) {
  return <Text style={s.body}>{children}</Text>;
}
export function Small({ children }: PropsWithChildren) {
  return <Text style={s.small}>{children}</Text>;
}
export function SectionLabel({ children }: PropsWithChildren) {
  return <Text style={s.sectionLabel}>{children}</Text>;
}
export function ErrorText({ text }: { text: string }) {
  return text ? (
    <Text accessibilityRole="alert" style={s.error}>
      {text}
    </Text>
  ) : null;
}

/** Aviso con color según tono (información, advertencia, etc.). */
export function Notice({
  tone = 'info',
  title,
  children,
}: PropsWithChildren<{ tone?: Tone; title?: string }>) {
  const c = toneColors[tone];
  return (
    <View
      accessibilityRole={tone === 'danger' ? 'alert' : undefined}
      style={[s.notice, { backgroundColor: c.bg, borderLeftColor: c.fg }]}
    >
      {title ? <Text style={[s.noticeTitle, { color: c.fg }]}>{title}</Text> : null}
      {typeof children === 'string' ? (
        <Text style={[s.noticeBody, { color: colors.ink }]}>{children}</Text>
      ) : (
        children
      )}
    </View>
  );
}

export function Pill({ label, tone = 'neutral' }: { label: string; tone?: Tone }) {
  const c = toneColors[tone];
  return (
    <View style={[s.pill, { backgroundColor: c.bg }]}>
      <Text style={[s.pillText, { color: c.fg }]}>{label}</Text>
    </View>
  );
}

export function Action({
  title,
  onPress,
  disabled = false,
  secondary = false,
  variant,
  icon,
  badge,
}: {
  title: string;
  onPress: () => void;
  disabled?: boolean;
  secondary?: boolean;
  variant?: 'primary' | 'secondary' | 'ghost' | 'danger';
  icon?: string;
  /** Numerito tipo notificación (arriba a la derecha). 0/undefined = oculto. */
  badge?: number;
}) {
  const v = variant ?? (secondary ? 'secondary' : 'primary');
  const showBadge = typeof badge === 'number' && badge > 0;
  const badgeLabel = showBadge ? (badge > 99 ? '99+' : String(badge)) : '';
  const bg =
    v === 'primary' ? colors.primary : v === 'secondary' ? colors.primarySoft : v === 'danger' ? colors.dangerSoft : 'transparent';
  const fg = v === 'primary' ? '#fff' : v === 'danger' ? colors.danger : colors.primaryDark;
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityState={{ disabled }}
      accessibilityLabel={showBadge ? `${title}, ${badgeLabel}` : title}
      disabled={disabled}
      onPress={onPress}
      style={({ pressed }) => [
        s.button,
        v === 'ghost' && s.buttonGhost,
        {
          backgroundColor: bg,
          opacity: disabled ? 0.45 : pressed ? 0.8 : 1,
          overflow: 'visible',
        },
      ]}
    >
      <View style={s.buttonInner}>
        {icon ? <Text style={{ fontSize: 17 }}>{icon}</Text> : null}
        <Text style={{ color: fg, fontWeight: '700', fontSize: 16, textAlign: 'center' }}>{title}</Text>
      </View>
      {showBadge ? (
        <View
          pointerEvents="none"
          style={s.badge}
          accessibilityElementsHidden
          importantForAccessibility="no-hide-descendants"
        >
          <Text style={s.badgeText}>{badgeLabel}</Text>
        </View>
      ) : null}
    </Pressable>
  );
}

/** Acceso del menú principal: ícono, título y descripción corta. */
export function Tile({
  icon,
  title,
  subtitle,
  badge,
  onPress,
}: {
  icon: string;
  title: string;
  subtitle?: string;
  badge?: number;
  onPress: () => void;
}) {
  const showBadge = typeof badge === 'number' && badge > 0;
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={showBadge ? `${title}, ${badge}` : title}
      onPress={onPress}
      style={({ pressed }) => [s.tile, pressed && { backgroundColor: '#f6fafb' }]}
    >
      <View style={s.tileIcon}>
        <Text style={{ fontSize: 22 }}>{icon}</Text>
      </View>
      <Text style={s.tileTitle} numberOfLines={2}>
        {title}
      </Text>
      {subtitle ? (
        <Text style={s.tileSubtitle} numberOfLines={2}>
          {subtitle}
        </Text>
      ) : null}
      {showBadge ? (
        <View style={[s.badge, { top: 10, right: 10 }]} pointerEvents="none">
          <Text style={s.badgeText}>{badge > 99 ? '99+' : badge}</Text>
        </View>
      ) : null}
    </Pressable>
  );
}

export function TileGrid({ children }: PropsWithChildren) {
  const items = React.Children.toArray(children).filter(Boolean);
  return (
    <View style={s.tileGrid}>
      {items.map((child, i) => (
        <View key={i} style={s.tileCell}>
          {child}
        </View>
      ))}
    </View>
  );
}

/** Opción seleccionable tipo tarjeta (equivale a un radio button). */
export function OptionCard({
  title,
  description,
  icon,
  selected,
  disabled,
  onPress,
}: {
  title: string;
  description?: string;
  icon?: string;
  selected: boolean;
  disabled?: boolean;
  onPress: () => void;
}) {
  return (
    <Pressable
      accessibilityRole="radio"
      accessibilityState={{ selected, disabled }}
      accessibilityLabel={title}
      disabled={disabled}
      onPress={onPress}
      style={({ pressed }) => [
        s.option,
        selected && s.optionSelected,
        { opacity: disabled ? 0.5 : pressed ? 0.85 : 1 },
      ]}
    >
      {icon ? (
        <View style={[s.tileIcon, selected && { backgroundColor: '#fff' }]}>
          <Text style={{ fontSize: 20 }}>{icon}</Text>
        </View>
      ) : null}
      <View style={{ flex: 1, gap: 2 }}>
        <Text style={s.optionTitle}>{title}</Text>
        {description ? <Text style={s.small}>{description}</Text> : null}
      </View>
      <View style={[s.radio, selected && s.radioOn]}>{selected ? <View style={s.radioDot} /> : null}</View>
    </Pressable>
  );
}

/** Indicador de pasos de un asistente (1 · 2 · 3 · 4). */
export function Steps({ steps, current }: { steps: string[]; current: number }) {
  return (
    <View style={s.steps} accessibilityLabel={`Paso ${current + 1} de ${steps.length}: ${steps[current]}`}>
      {steps.map((label, i) => {
        const done = i < current;
        const active = i === current;
        return (
          <View key={label} style={s.step}>
            <View style={[s.stepDot, (done || active) && s.stepDotOn]}>
              <Text style={[s.stepNum, (done || active) && { color: '#fff' }]}>{done ? '✓' : i + 1}</Text>
            </View>
            <Text style={[s.stepLabel, active && { color: colors.ink, fontWeight: '700' }]} numberOfLines={1}>
              {label}
            </Text>
          </View>
        );
      })}
    </View>
  );
}

export function InfoRow({ label, value }: { label: string; value?: string | null }) {
  return (
    <View style={s.infoRow}>
      <Text style={s.infoLabel}>{label}</Text>
      <Text style={s.infoValue}>{value || '—'}</Text>
    </View>
  );
}

export function Field({
  label,
  error,
  hint,
  ...props
}: TextInputProps & { label: string; error?: string; hint?: string }) {
  const [focused, setFocused] = useState(false);
  return (
    <View style={{ gap: 6 }}>
      <Text style={s.label}>{label}</Text>
      <TextInput
        accessibilityLabel={label}
        placeholderTextColor="#93a8b3"
        {...props}
        onFocus={(e) => {
          setFocused(true);
          props.onFocus?.(e);
        }}
        onBlur={(e) => {
          setFocused(false);
          props.onBlur?.(e);
        }}
        style={[s.input, focused && s.inputFocused, error ? s.inputError : null, props.style]}
      />
      {error ? (
        <Text accessibilityRole="alert" style={s.fieldError}>
          {error}
        </Text>
      ) : hint ? (
        <Text style={s.fieldHint}>{hint}</Text>
      ) : null}
    </View>
  );
}

export function Loading() {
  return <ActivityIndicator size="large" color={colors.primary} style={{ margin: 28 }} />;
}

export const s = StyleSheet.create({
  page: { padding: 18, gap: 14, paddingBottom: 48 },
  card: {
    padding: 16,
    borderRadius: 16,
    backgroundColor: colors.surface,
    borderWidth: 1,
    borderColor: colors.border,
    gap: 10,
  },
  /** Turno pendiente / por atender: más presente. */
  cardAlive: {
    borderColor: colors.primary,
    borderWidth: 1.5,
    shadowColor: colors.primary,
    shadowOpacity: 0.1,
    shadowRadius: 8,
    shadowOffset: { width: 0, height: 2 },
    elevation: 2,
  },
  /** Turno ya pasado / atendido: más apagado. */
  cardPast: {
    backgroundColor: '#eef3f5',
    borderColor: '#d5e0e5',
  },
  cardHero: {
    backgroundColor: colors.primary,
    borderColor: colors.primary,
    padding: 18,
  },
  title: { color: colors.ink, fontSize: 24, fontWeight: '800' },
  subtitle: { color: colors.ink, fontSize: 18, fontWeight: '700' },
  body: { color: colors.muted, fontSize: 16, lineHeight: 23 },
  small: { color: colors.muted, fontSize: 14, lineHeight: 20 },
  sectionLabel: {
    color: colors.muted,
    fontSize: 13,
    fontWeight: '700',
    letterSpacing: 0.6,
    textTransform: 'uppercase',
    marginTop: 6,
  },
  label: { color: colors.ink, fontSize: 14, fontWeight: '600' },
  input: {
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: 12,
    backgroundColor: '#fff',
    paddingHorizontal: 14,
    paddingVertical: 13,
    color: colors.ink,
    fontSize: 16,
  },
  inputFocused: { borderColor: colors.primary, borderWidth: 1.5 },
  inputError: { borderColor: colors.danger, borderWidth: 1.5 },
  fieldError: { color: colors.danger, fontSize: 13, lineHeight: 18 },
  fieldHint: { color: colors.muted, fontSize: 13, lineHeight: 18 },
  button: {
    minHeight: 50,
    paddingVertical: 13,
    paddingHorizontal: 16,
    borderRadius: 12,
    justifyContent: 'center',
    position: 'relative',
  },
  buttonGhost: { minHeight: 44, paddingVertical: 10 },
  buttonInner: { flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 8 },
  badge: {
    position: 'absolute',
    top: -6,
    right: -6,
    minWidth: 20,
    height: 20,
    paddingHorizontal: 5,
    borderRadius: 10,
    backgroundColor: colors.danger,
    alignItems: 'center',
    justifyContent: 'center',
    borderWidth: 2,
    borderColor: '#fff',
  },
  badgeText: { color: '#fff', fontSize: 11, fontWeight: '800', lineHeight: 13 },
  error: {
    color: colors.danger,
    backgroundColor: colors.dangerSoft,
    padding: 12,
    borderRadius: 10,
    fontSize: 15,
    lineHeight: 22,
  },
  notice: { borderRadius: 12, padding: 12, gap: 4, borderLeftWidth: 4 },
  noticeTitle: { fontWeight: '800', fontSize: 15 },
  noticeBody: { fontSize: 15, lineHeight: 21 },
  pill: { alignSelf: 'flex-start', borderRadius: 999, paddingHorizontal: 10, paddingVertical: 4 },
  pillText: { fontSize: 13, fontWeight: '700' },
  tileGrid: { flexDirection: 'row', flexWrap: 'wrap', marginHorizontal: -6 },
  tileCell: { width: '50%', padding: 6 },
  tile: {
    flex: 1,
    backgroundColor: colors.surface,
    borderRadius: 16,
    borderWidth: 1,
    borderColor: colors.border,
    padding: 14,
    minHeight: 124,
    gap: 6,
  },
  tileIcon: {
    width: 42,
    height: 42,
    borderRadius: 12,
    backgroundColor: colors.primarySoft,
    alignItems: 'center',
    justifyContent: 'center',
  },
  tileTitle: { color: colors.ink, fontSize: 16, fontWeight: '700' },
  tileSubtitle: { color: colors.muted, fontSize: 13, lineHeight: 18 },
  option: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 12,
    padding: 14,
    borderRadius: 14,
    borderWidth: 1.5,
    borderColor: colors.border,
    backgroundColor: '#fff',
  },
  optionSelected: { borderColor: colors.primary, backgroundColor: colors.primarySoft },
  optionTitle: { color: colors.ink, fontSize: 16, fontWeight: '700' },
  radio: {
    width: 22,
    height: 22,
    borderRadius: 11,
    borderWidth: 2,
    borderColor: '#a9bcc6',
    alignItems: 'center',
    justifyContent: 'center',
  },
  radioOn: { borderColor: colors.primary },
  radioDot: { width: 11, height: 11, borderRadius: 6, backgroundColor: colors.primary },
  steps: { flexDirection: 'row', gap: 4 },
  step: { flex: 1, alignItems: 'center', gap: 4 },
  stepDot: {
    width: 28,
    height: 28,
    borderRadius: 14,
    backgroundColor: '#e2eaee',
    alignItems: 'center',
    justifyContent: 'center',
  },
  stepDotOn: { backgroundColor: colors.primary },
  stepNum: { color: colors.muted, fontWeight: '800', fontSize: 13 },
  stepLabel: { color: colors.muted, fontSize: 12 },
  infoRow: { flexDirection: 'row', justifyContent: 'space-between', gap: 12, paddingVertical: 2 },
  infoLabel: { color: colors.muted, fontSize: 15 },
  infoValue: { color: colors.ink, fontSize: 15, fontWeight: '600', flexShrink: 1, textAlign: 'right' },
});
