import { useEffect, useRef, useState } from 'react'
import L from 'leaflet'
import 'leaflet/dist/leaflet.css'
import type { Candidate, Route, Stop } from './api'

const CENTER: L.LatLngTuple = [41.025, 29.013]
const OSM = '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap contributors</a>'
const ORS = '© <a href="https://openrouteservice.org/">openrouteservice.org</a> by HeiGIT'

interface Props {
  stops: Stop[]
  candidates: Candidate[]
  startPoint?: Candidate | null
  endPoint?: Candidate | null
  endingRoute?: Route | null
  selected: number | null
  onSelect: (index: number) => void
}

export default function RouteMap({
  stops, candidates, startPoint, endPoint, endingRoute, selected, onSelect,
}: Props) {
  const element = useRef<HTMLDivElement>(null)
  const map = useRef<L.Map | null>(null)
  const markers = useRef<L.Marker[]>([])
  const [tilesUnavailable, setTilesUnavailable] = useState(false)

  useEffect(() => {
    if (!element.current) return
    const instance = L.map(element.current, { scrollWheelZoom: false, zoomControl: false })
    instance.setView(CENTER, 11)
    instance.attributionControl.setPrefix(false)
    L.control.zoom({ position: 'topright', zoomInTitle: 'Yakınlaştır', zoomOutTitle: 'Uzaklaştır' }).addTo(instance)
    const tiles = L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
      maxZoom: 19, attribution: OSM,
    }).addTo(instance)
    tiles.on('tileerror', () => setTilesUnavailable(true))
    tiles.on('tileload', () => setTilesUnavailable(false))
    map.current = instance
    const resize = new ResizeObserver(() => instance.invalidateSize({ pan: false }))
    resize.observe(element.current)
    return () => {
      resize.disconnect()
      instance.remove()
      map.current = null
    }
  }, [])

  useEffect(() => {
    const instance = map.current
    if (!instance) return
    const features = L.featureGroup().addTo(instance)
    const places = stops.length ? stops.map((stop) => stop.details.place) : candidates
    const routes = [
      ...stops.flatMap((stop) => stop.inbound_route ? [stop.inbound_route] : []),
      ...(endingRoute ? [endingRoute] : []),
    ]
    for (const route of routes) {
      L.geoJSON(route.geometry, { style: { color: '#A13F26', weight: 5, opacity: 0.9 } }).addTo(features)
    }
    if (routes.length) instance.attributionControl.addAttribution(ORS)
    markers.current = places.map((place, index) => {
      const pin = document.createElement('span')
      pin.textContent = String(index + 1)
      const popup = document.createElement('span')
      popup.textContent = place.name
      const marker = L.marker([place.coordinate.latitude, place.coordinate.longitude], {
        title: place.name,
        icon: L.divIcon({ className: 'map-pin', html: pin, iconSize: [32, 32], iconAnchor: [16, 16], popupAnchor: [0, -16] }),
      }).bindPopup(popup).addTo(features)
      marker.on('click', () => onSelect(index))
      return marker
    })
    const addEndpoint = (place: Candidate, label: string, className: string) => {
      const pin = document.createElement('span')
      pin.textContent = label
      const popup = document.createElement('span')
      popup.textContent = place.name
      L.marker([place.coordinate.latitude, place.coordinate.longitude], {
        title: `${label === 'S' ? 'Başlangıç' : 'Bitiş'}: ${place.name}`,
        icon: L.divIcon({
          className, html: pin, iconSize: [32, 32], iconAnchor: [16, 16], popupAnchor: [0, -16],
        }),
      }).bindPopup(popup).addTo(features)
    }
    if (startPoint && !places.some((place) => place.place_id === startPoint.place_id)) {
      addEndpoint(startPoint, startPoint.place_id === endPoint?.place_id ? 'S/B' : 'S', 'map-endpoint map-start')
    }
    if (endPoint && !places.some((place) => place.place_id === endPoint.place_id) &&
        endPoint.place_id !== startPoint?.place_id) {
      addEndpoint(endPoint, 'B', 'map-endpoint map-finish')
    }
    if (places.length || routes.length) {
      instance.fitBounds(features.getBounds(), { padding: [30, 30], maxZoom: 16, animate: false })
    } else {
      instance.setView(CENTER, 11, { animate: false })
    }
    return () => {
      markers.current = []
      if (routes.length) instance.attributionControl.removeAttribution(ORS)
      features.remove()
    }
  }, [stops, candidates, startPoint, endPoint, endingRoute, onSelect])

  useEffect(() => {
    if (selected !== null) {
      const marker = markers.current[selected]
      if (marker) marker.openPopup()
    }
  }, [selected])

  return (
    <div className="map-frame">
      <div ref={element} aria-label="İstanbul gezi haritası" className="leaflet-map" />
      {tilesUnavailable && <p className="map-notice" role="status">Harita zemini şu anda yüklenemiyor.</p>}
    </div>
  )
}
