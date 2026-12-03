/** Speed of one player from the camera and from the vest's GPS.
    Each reading counts by the inverse square of its own error: the tracker's filter
    states its error, and the receiver's data sheet gives 0.1 m/s, which grows with
    the geometry of the satellites (HDOP). With one source missing the other stands alone. */
export interface Joined { kmh: number; error: number; camera: number | null; gps: number | null; share: number }

const GPS_ERROR = 0.1 * 3.6;

export function joinSpeed(camera: number | null, cameraError: number | null, gps: number | null, hdop: number | null, satellites: number | null): Joined | null {
  const gpsOk = gps != null && (satellites ?? 0) >= 5 && (hdop ?? 99) <= 4;
  const ce = cameraError != null ? Math.max(0.3, cameraError * 3.6) : 2.5, ge = GPS_ERROR * Math.max(1, hdop ?? 1);
  if (camera == null && !gpsOk) return null;
  if (camera == null) return { kmh: gps!, error: ge, camera: null, gps, share: 0 };
  if (!gpsOk) return { kmh: camera, error: ce, camera, gps: null, share: 1 };
  const wc = 1 / ce ** 2, wg = 1 / ge ** 2;
  return { kmh: (camera * wc + gps! * wg) / (wc + wg), error: Math.sqrt(1 / (wc + wg)), camera, gps, share: wc / (wc + wg) };
}
