/** Source colors — consistent across map markers, charts, and tables. */

export const SOURCE_COLORS: Record<string, string> = {
  'OpenMeteo_best_match': '#3498db',
  'OpenMeteo_ecmwf_ifs': '#2ecc71',
  'OpenMeteo_era5': '#95a5a6',
  'OpenMeteo_era5_land': '#bdc3c7',
  'OpenMeteo_Forecast': '#9b59b6',
  'METAR_LELL': '#e74c3c',
  'METAR_LEBL': '#e67e22',
  'HiRes_meteofrance_arome_france_hd': '#8e44ad',
  'HiRes_dmi_harmonie_arome_europe': '#0d6efd',
  'HiRes_icon_d2': '#7f8c8d',
};

// XEMA stations get auto-generated teal shades
const XEMA_BASE_COLORS = ['#1abc9c', '#16a085', '#27ae60', '#f39c12', '#d4ac0d', '#a0522d', '#7d6608'];
let xemaIdx = 0;

export function getColor(source: string): string {
  if (SOURCE_COLORS[source]) return SOURCE_COLORS[source];
  if (source.startsWith('XEMA_')) {
    const key = source;
    if (!SOURCE_COLORS[key]) {
      SOURCE_COLORS[key] = XEMA_BASE_COLORS[xemaIdx % XEMA_BASE_COLORS.length];
      xemaIdx++;
    }
    return SOURCE_COLORS[key];
  }
  return '#34495e';
}

export function typeBadgeClass(type: string): string {
  switch (type) {
    case 'METAR': return 'badge-metar';
    case 'XEMA': return 'badge-xema';
    case 'Model': return 'badge-model';
    case 'HiRes': return 'badge-model';
    case 'Meteoclimatic': return 'badge-mc';
    case 'SYNOP': return 'badge-synop';
    default: return '';
  }
}

export const MARKER_COLORS: Record<string, string> = {
  METAR: '#e74c3c',
  XEMA: '#1abc9c',
  Model: '#3498db',
  Meteoclimatic: '#27ae60',
  SYNOP: '#8e44ad',
};
