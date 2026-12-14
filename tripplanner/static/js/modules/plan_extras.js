import { buildPackingItems, formatPlaceLabel, placeName } from "./icons.js";

export function renderInteractiveMap(plan, placesByName, target) {
  const coordsByPlace = new Map();
  for (const p of plan.live_info?.attractions || []) {
    if (typeof p.latitude !== "number" || typeof p.longitude !== "number") continue;
    const label = formatPlaceLabel(
      { place_name: p.local_name || p.name, place_name_uk: p.name_uk },
      placesByName
    );
    const entry = [p.latitude, p.longitude, label];
    if (p.name) coordsByPlace.set(p.name.toLocaleLowerCase("uk-UA"), entry);
    if (p.local_name) coordsByPlace.set(p.local_name.toLocaleLowerCase("uk-UA"), entry);
  }

  let updateMapForDay = () => {};
  const hasDestinationCoords =
    typeof plan.live_info?.latitude === "number"
    && typeof plan.live_info?.longitude === "number";

  if (typeof window.L !== "object" || window.L === null || (!hasDestinationCoords && coordsByPlace.size === 0)) {
    return updateMapForDay;
  }

  const interactiveMapSection = document.createElement("section");
  interactiveMapSection.className = "plan-map-card";
  interactiveMapSection.setAttribute("aria-label", "Інтерактивна мапа маршруту");
  const mapHeader = document.createElement("div");
  mapHeader.className = "plan-map-header";
  const mapTitle = document.createElement("h3");
  mapTitle.textContent = "Інтерактивна мапа точок";
  const mapHint = document.createElement("span");
  mapHint.className = "hint";
  mapHint.textContent = "OpenStreetMap · перемикайте дні нижче";
  mapHeader.append(mapTitle, mapHint);
  const mapCanvas = document.createElement("div");
  mapCanvas.className = "plan-map-canvas";
  interactiveMapSection.append(mapHeader, mapCanvas);
  target.append(interactiveMapSection);

  const center = hasDestinationCoords
    ? [plan.live_info.latitude, plan.live_info.longitude]
    : Array.from(coordsByPlace.values())[0].slice(0, 2);
  const leafletMap = window.L.map(mapCanvas, { scrollWheelZoom: false }).setView(center, 13);
  const primaryTiles = window.L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
    attribution: "© OpenStreetMap contributors",
    maxZoom: 19,
    referrerPolicy: "strict-origin-when-cross-origin",
  }).addTo(leafletMap);
  let tileErrors = 0;
  let switchedToFallback = false;
  primaryTiles.on("tileerror", () => {
    tileErrors += 1;
    if (tileErrors >= 3 && !switchedToFallback) {
      switchedToFallback = true;
      leafletMap.removeLayer(primaryTiles);
      window.L.tileLayer("https://{s}.tile.openstreetmap.fr/hot/{z}/{x}/{y}.png", {
        attribution: "© OpenStreetMap contributors, HOT",
        maxZoom: 19,
        referrerPolicy: "strict-origin-when-cross-origin",
      }).addTo(leafletMap);
    }
  });
  const mapLayer = window.L.layerGroup().addTo(leafletMap);

  updateMapForDay = (selectedKey) => {
    mapLayer.clearLayers();
    const daysSubset = selectedKey === "all"
      ? plan.days
      : [plan.days[Number(selectedKey)]].filter(Boolean);
    const points = [];
    daysSubset.forEach((day) => {
      day.activities.forEach((activity) => {
        const match = coordsByPlace.get(placeName(activity).toLocaleLowerCase("uk-UA"));
        if (match) points.push(match);
      });
    });
    if (!points.length && coordsByPlace.size) {
      Array.from(coordsByPlace.values()).slice(0, 8).forEach((entry) => points.push(entry));
    }
    const latLngs = [];
    points.forEach(([lat, lon, label], idx) => {
      const marker = window.L.marker([lat, lon]).addTo(mapLayer);
      marker.bindPopup(`${idx + 1}. ${label}`);
      latLngs.push([lat, lon]);
    });
    if (latLngs.length >= 2) {
      window.L.polyline(latLngs, { color: "#146c53", weight: 3, dashArray: "6 6" }).addTo(mapLayer);
    }
    if (latLngs.length) {
      leafletMap.fitBounds(window.L.latLngBounds(latLngs), { padding: [28, 28], maxZoom: 15 });
    } else {
      leafletMap.setView(center, 13);
    }
    window.setTimeout(() => leafletMap.invalidateSize(), 60);
  };
  window.setTimeout(() => updateMapForDay("all"), 0);
  return updateMapForDay;
}

export function renderPackingChecklist(plan, jobId, target) {
  const packingSection = document.createElement("details");
  packingSection.className = "plan-details packing-card";
  const packingSummary = document.createElement("summary");
  packingSummary.textContent = "Чеклист речей у дорогу";
  const packingBody = document.createElement("div");
  packingBody.className = "plan-details-content";
  const packingItems = buildPackingItems(plan);
  const packingStorageKey = `tripplanner:packing:${jobId}`;
  let packedSet = new Set();
  try {
    const savedPacking = JSON.parse(localStorage.getItem(packingStorageKey) || "[]");
    if (Array.isArray(savedPacking)) {
      packedSet = new Set(savedPacking.filter((v) => typeof v === "string"));
    }
  } catch {
    packedSet = new Set();
  }
  const packingList = document.createElement("ul");
  packingList.className = "packing-list";
  for (const itemText of packingItems) {
    const li = document.createElement("li");
    const label = document.createElement("label");
    label.className = "packing-item";
    const checkbox = document.createElement("input");
    checkbox.type = "checkbox";
    checkbox.checked = packedSet.has(itemText);
    checkbox.addEventListener("change", () => {
      if (checkbox.checked) packedSet.add(itemText);
      else packedSet.delete(itemText);
      try {
        localStorage.setItem(packingStorageKey, JSON.stringify(Array.from(packedSet)));
      } catch {
        // Ignore storage quota errors
      }
    });
    const textNode = document.createElement("span");
    textNode.textContent = itemText;
    label.append(checkbox, textNode);
    li.append(label);
    packingList.append(li);
  }
  packingBody.append(packingList);
  packingSection.append(packingSummary, packingBody);
  target.append(packingSection);
}
