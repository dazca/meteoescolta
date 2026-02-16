/// <reference types="vite/client" />

declare module 'plotly.js-dist-min' {
  const Plotly: typeof import('plotly.js');
  export default Plotly;
}

declare module 'leaflet.heat' {
  import * as L from 'leaflet';
  export function heatLayer(
    latlngs: [number, number, number][],
    options?: Record<string, unknown>
  ): L.Layer;
}
