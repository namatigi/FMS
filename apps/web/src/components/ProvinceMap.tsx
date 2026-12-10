import 'leaflet/dist/leaflet.css';
import L from 'leaflet';
import type { Feature, FeatureCollection, Geometry } from 'geojson';
import { useMemo } from 'react';
import { CircleMarker, GeoJSON, MapContainer, Popup, TileLayer } from 'react-leaflet';
import { Link, useNavigate } from 'react-router-dom';
import provincesGeo from '../data/zambia-provinces.json';
import { formatDays, num } from '../lib/format';
import { productLabel, type RegProvince } from '../types';
import { docRisk } from '../pages/erb/common';
import { STATUS } from '../lib/theme';

export interface ProvinceShapeProps {
  id: number;
  code: string;
  name: string;
}

/** Zambia's 10 provinces (geoBoundaries gbOpen ZMB ADM1, CC BY 4.0), simplified to ~650 m. */
export const PROVINCE_SHAPES = provincesGeo as unknown as FeatureCollection<Geometry, ProvinceShapeProps>;

const RISK_ORDER = { high: 3, medium: 2, low: 1, 'n/a': 0 } as const;
type Risk = keyof typeof RISK_ORDER;
export const RISK_COLORS: Record<Risk, string> = { high: STATUS.bad, medium: STATUS.warn, low: STATUS.good, 'n/a': STATUS.none };
const STATION_COLORS: Record<string, string> = { online: STATUS.good, degraded: STATUS.warn, offline: STATUS.bad };

/** Worst days-of-cover risk across the province's products (same rule as the old tile map). */
export function provinceRisk(p: RegProvince | undefined): Risk {
  if (!p) return 'n/a';
  return (p.by_product ?? [])
    .filter((b) => num(b.capacity_l) > 0)
    .map((b) => docRisk(b.days_of_cover) as Risk)
    .reduce<Risk>((a, r) => (RISK_ORDER[r] > RISK_ORDER[a] ? r : a), 'n/a');
}

export interface MapStation {
  station_id: string;
  code: string;
  name: string;
  connectivity: string;
  town?: string | null;
  latitude?: number | null;
  longitude?: number | null;
}

const esc = (s: string) => s.replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]!);

/**
 * Real map of Zambia (OpenStreetMap tiles) with the province boundaries.
 * Provinces are coloured by stock-out risk; hovering shows a summary and clicking opens the province.
 * With `focusId` the map zooms to that province, dims the others and can show its stations.
 */
export default function ProvinceMap({
  provinces,
  focusId,
  stations,
  height = 520,
  clickable = true,
}: {
  provinces: RegProvince[];
  focusId?: number;
  stations?: MapStation[];
  height?: number;
  clickable?: boolean;
}) {
  const navigate = useNavigate();
  const byId = useMemo(() => new Map(provinces.map((p) => [p.province_id, p])), [provinces]);
  const bounds = useMemo(() => {
    const feats = focusId == null ? PROVINCE_SHAPES.features : PROVINCE_SHAPES.features.filter((f) => f.properties.id === focusId);
    return L.geoJSON({ type: 'FeatureCollection', features: feats } as FeatureCollection).getBounds().pad(0.04);
  }, [focusId]);

  const style = (f?: Feature<Geometry, ProvinceShapeProps>): L.PathOptions => {
    const id = f?.properties.id;
    const color = RISK_COLORS[provinceRisk(id != null ? byId.get(id) : undefined)];
    const dim = focusId != null && id !== focusId;
    return {
      color: dim ? '#94a3b8' : '#1e293b',
      weight: focusId != null && id === focusId ? 2.5 : 1,
      fillColor: dim ? '#94a3b8' : color,
      fillOpacity: dim ? 0.08 : focusId != null ? 0.12 : 0.35,
    };
  };

  const onEach = (f: Feature<Geometry, ProvinceShapeProps>, layer: L.Layer) => {
    const { id, name } = f.properties;
    const p = byId.get(id);
    const lines = [`<strong>${esc(name)}</strong>`];
    if (p) {
      lines.push(`${p.online}/${p.stations} stations online`);
      for (const b of (p.by_product ?? []).filter((x) => num(x.capacity_l) > 0)) {
        lines.push(`${esc(productLabel(b.product_code))}: ${esc(formatDays(b.days_of_cover))} of cover`);
      }
    } else {
      lines.push('No stations');
    }
    if (clickable && id !== focusId) lines.push('<em>Click for province details</em>');
    const path = layer as L.Path;
    path.bindTooltip(lines.join('<br>'), { sticky: true, direction: 'top', className: 'province-tip' });
    if (clickable && id !== focusId) {
      path.on('click', () => navigate(`/erb/provinces/${id}`));
      path.on('mouseover', () => path.setStyle({ weight: 2.5, fillOpacity: 0.55 }));
      path.on('mouseout', () => path.setStyle(style(f)));
    }
  };

  const pts = (stations ?? []).filter((s) => s.latitude != null && s.longitude != null);
  // GeoJSON layers don't restyle when props change; the key remounts them when the data does.
  const dataKey = `${focusId ?? 'all'}:${provinces.map((p) => `${p.province_id}-${p.online}-${provinceRisk(p)}`).join(',')}`;

  return (
    <div className="map-wrap province-map" style={{ height }}>
      {/* No wheel zoom: on a scrolling page the wheel must scroll the page. Zoom with +/- or double-click. */}
      <MapContainer bounds={bounds} scrollWheelZoom={false} style={{ height: '100%', width: '100%' }} aria-label={focusId == null ? 'Map of Zambia by province' : 'Province map'}>
        <TileLayer
          attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors · Boundaries: <a href="https://www.geoboundaries.org">geoBoundaries</a> (CC BY 4.0)'
          url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
        />
        <GeoJSON key={dataKey} data={PROVINCE_SHAPES}style={style as L.StyleFunction} onEachFeature={onEach} />
        {pts.map((s) => (
          <CircleMarker
            key={s.station_id}
            center={[Number(s.latitude), Number(s.longitude)]}
            radius={7}
            pathOptions={{ color: '#fff', weight: 2, fillColor: STATION_COLORS[s.connectivity] ?? '#64748b', fillOpacity: 0.95 }}
          >
            <Popup>
              <strong>{s.name}</strong>
              <br />
              {s.code}
              {s.town ? ` · ${s.town}` : ''} · {s.connectivity}
              <br />
              <Link to={`/stations/${s.station_id}`}>Open station →</Link>
            </Popup>
          </CircleMarker>
        ))}
      </MapContainer>
      <div className="map-legend" aria-hidden="true">
        {pts.length
          ? Object.entries(STATION_COLORS).map(([k, c]) => (
              <span key={k}>
                <i style={{ background: c }} /> {k}
              </span>
            ))
          : (['high', 'medium', 'low'] as Risk[]).map((k) => (
              <span key={k}>
                <i style={{ background: RISK_COLORS[k] }} /> {k} risk
              </span>
            ))}
      </div>
    </div>
  );
}
