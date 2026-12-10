/*
 * Background maps: the grey street map (default) or satellite photos.
 * One shared choice for every map on the page, remembered in this browser.
 *
 * Satellite tiles: Esri World Imagery (free to use with this attribution, no key needed).
 * A labels layer on top keeps road and place names readable over the photos.
 */
import { ref, watch } from 'vue'
import L from 'leaflet'

export type Basemap = 'street' | 'satellite'

const KEY = 'sca-basemap'
function saved(): Basemap {
  try {
    return localStorage.getItem(KEY) === 'satellite' ? 'satellite' : 'street'
  } catch {
    return 'street'
  }
}

/** The current choice, shared by all maps. */
export const basemap = ref<Basemap>(saved())
watch(basemap, (b) => {
  try {
    localStorage.setItem(KEY, b)
  } catch {
    /* storage blocked: the choice lasts for this visit only */
  }
})

function streetLayers(): L.Layer[] {
  // OpenStreetMap tiles, turned grey with CSS (.tiles-muted) so status colours stand out.
  return [
    L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
      attribution: '&copy; OpenStreetMap contributors',
      maxZoom: 19,
      className: 'tiles-muted',
    }),
  ]
}

function satelliteLayers(): L.Layer[] {
  return [
    L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}', {
      attribution: 'Imagery &copy; Esri, Maxar, Earthstar Geographics, and the GIS User Community',
      maxZoom: 19,
      maxNativeZoom: 18,
    }),
    L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/Reference/World_Boundaries_and_Places/MapServer/tile/{z}/{y}/{x}', {
      maxZoom: 19,
      maxNativeZoom: 18,
      pane: 'labels',
      opacity: 0.9,
    }),
  ]
}

/**
 * Add the chosen background to a map and keep it in step with the switch.
 * `onChange` runs after each switch (e.g. to restyle the dimming around the zones).
 * Returns a function that stops following the switch (call it when the map is removed).
 */
export function attachBasemap(map: L.Map, onChange?: (b: Basemap) => void): () => void {
  let current: L.Layer[] = []
  // Place names sit above the zone shading (overlayPane, z 400) and below the sensor pins (markerPane, z 600).
  if (!map.getPane('labels')) {
    const pane = map.createPane('labels')
    pane.style.zIndex = '450'
    pane.style.pointerEvents = 'none'
  }
  const apply = (b: Basemap) => {
    for (const l of current) map.removeLayer(l)
    current = b === 'satellite' ? satelliteLayers() : streetLayers()
    for (const l of current) l.addTo(map)
    onChange?.(b)
  }
  apply(basemap.value)
  return watch(basemap, apply)
}

/** Dimming outside the pilot zones: light over the street map, darker over satellite photos. */
export const dimStyle = (b: Basemap) =>
  b === 'satellite' ? { fillColor: '#0b0b0b', fillOpacity: 0.45 } : { fillColor: '#f2f2f0', fillOpacity: 0.62 }
