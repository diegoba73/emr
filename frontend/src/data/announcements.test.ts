import { ANNOUNCEMENTS, getActiveAnnouncements } from './announcements';

describe('getActiveAnnouncements (legacy stub)', () => {
  it('ya no expone ítems estáticos (fuente = API)', () => {
    expect(ANNOUNCEMENTS).toEqual([]);
    expect(getActiveAnnouncements('staff')).toEqual([]);
    expect(getActiveAnnouncements('paciente')).toEqual([]);
  });
});
