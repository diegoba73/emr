import React, { useEffect, useState } from 'react';
import { Pressable, Text, View } from 'react-native';
import {
  Announcement,
  AnnouncementAudience,
  fetchActiveAnnouncements,
} from '../lib/announcements';
import { Body, Card, colors, Title } from './ui';

export interface AnnouncementsBannerProps {
  audience?: AnnouncementAudience;
  heading?: string;
  /** Segundos entre rotaciones (default 30). */
  intervalSec?: number;
}

/**
 * Carrusel de novedades en el inicio móvil: una a la vez, rotación indefinida.
 */
export default function AnnouncementsBanner({
  audience = 'all',
  heading = 'Novedades',
  intervalSec = 30,
}: AnnouncementsBannerProps) {
  const [items, setItems] = useState<Announcement[]>([]);
  const [index, setIndex] = useState(0);
  const [dismissed, setDismissed] = useState(false);

  useEffect(() => {
    let cancelled = false;
    fetchActiveAnnouncements(audience)
      .then((rows) => {
        if (!cancelled) {
          setItems(rows);
          setIndex(0);
        }
      })
      .catch(() => {
        if (!cancelled) setItems([]);
      });
    return () => {
      cancelled = true;
    };
  }, [audience]);

  useEffect(() => {
    if (dismissed || items.length <= 1) return undefined;
    const ms = Math.max(5, intervalSec) * 1000;
    const id = setInterval(() => {
      setIndex((i) => (i + 1) % items.length);
    }, ms);
    return () => clearInterval(id);
  }, [dismissed, items.length, intervalSec]);

  if (!items.length || dismissed) {
    return null;
  }

  const item = items[index % items.length];

  return (
    <Card>
      <View
        style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'flex-start', gap: 8 }}
        accessibilityLabel="Novedades"
      >
        <Title>{heading}</Title>
        <Pressable
          accessibilityRole="button"
          accessibilityLabel="Ocultar novedades"
          onPress={() => setDismissed(true)}
          hitSlop={8}
          style={({ pressed }) => ({ opacity: pressed ? 0.6 : 1, padding: 4 })}
        >
          <Text style={{ color: colors.muted, fontSize: 18, fontWeight: '700' }}>×</Text>
        </Pressable>
      </View>
      <View style={{ gap: 4, minHeight: 64 }}>
        <Text style={{ color: colors.ink, fontWeight: '700', fontSize: 16 }}>{item.title}</Text>
        {item.date ? (
          <Text style={{ color: colors.muted, fontSize: 12 }}>{item.date}</Text>
        ) : null}
        <Body>{item.body}</Body>
      </View>
      {items.length > 1 ? (
        <View
          style={{ flexDirection: 'row', gap: 6, marginTop: 10, alignItems: 'center' }}
          accessibilityLabel={`Novedad ${index + 1} de ${items.length}`}
        >
          {items.map((n, i) => (
            <View
              key={n.id}
              style={{
                width: i === index ? 16 : 7,
                height: 7,
                borderRadius: 999,
                backgroundColor: i === index ? colors.primary : colors.border,
              }}
            />
          ))}
        </View>
      ) : null}
    </Card>
  );
}
