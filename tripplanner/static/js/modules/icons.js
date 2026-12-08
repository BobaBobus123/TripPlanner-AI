import { sourceLabels } from "./constants.js";

export function createSourceBadge(source) {
  if (!sourceLabels[source]) return null;
  const sourceBadge = document.createElement("span");
  sourceBadge.className = "status-pill trip-origin-pill";
  sourceBadge.dataset.source = source;
  sourceBadge.title = `Джерело плану: ${source}`;
  sourceBadge.textContent = sourceLabels[source];
  return sourceBadge;
}


export function createSvgIcon(paths, size = 18) {
  const svgNS = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(svgNS, "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("fill", "none");
  svg.setAttribute("stroke", "currentColor");
  svg.setAttribute("stroke-width", "1.9");
  svg.setAttribute("stroke-linecap", "round");
  svg.setAttribute("stroke-linejoin", "round");
  svg.setAttribute("width", String(size));
  svg.setAttribute("height", String(size));
  svg.setAttribute("aria-hidden", "true");
  for (const [tag, attrs] of paths) {
    const node = document.createElementNS(svgNS, tag);
    for (const [key, val] of Object.entries(attrs)) {
      node.setAttribute(key, String(val));
    }
    svg.append(node);
  }
  return svg;
}


export function destinationTheme(destination = "") {
  const text = destination.toLocaleLowerCase("uk-UA");
  if (/карпат|говер|буков|альп|alps|tatr|татр|mountain|zakopane/.test(text)) return "mountains";
  if (/барсел|barcel|одес|odes|море|coast|nice|split|ніцц|лісабон|lisbon/.test(text)) return "coast";
  if (/праг|prague|крак|krak|віден|vienna|париж|paris|рим|rome|лондон|london/.test(text)) return "europe";
  return "old-town";
}


export function createDestinationArtwork(destination) {
  const theme = destinationTheme(destination);
  const cover = document.createElement("div");
  cover.className = "trip-card-cover";
  cover.dataset.theme = theme;
  const iconPaths = {
    mountains: [
      ["path", {d: "m3 20 6-11 4 6 3-4 5 9H3Z"}],
      ["path", {d: "m9 9 2.2 3.5"}]
    ],
    coast: [
      ["circle", {cx: 12, cy: 8, r: 3}],
      ["path", {d: "M2 15c2-1.6 4-1.6 6 0s4 1.6 6 0 4-1.6 6 0"}],
      ["path", {d: "M2 19c2-1.6 4-1.6 6 0s4 1.6 6 0 4-1.6 6 0"}]
    ],
    europe: [
      ["path", {d: "M4 21h16"}],
      ["path", {d: "M6 21V11l6-7 6 7v10"}],
      ["path", {d: "M10 21v-5a2 2 0 1 1 4 0v5"}]
    ],
    "old-town": [
      ["path", {d: "M3 21h18"}],
      ["path", {d: "M5 21V9l4-3 4 3v12"}],
      ["path", {d: "M13 21V11l3-2 3 2v10"}]
    ]
  };
  cover.append(createSvgIcon(iconPaths[theme], 22));
  return cover;
}


export function weatherDescription(code) {
  if (code === 0) return "Ясно";
  if (code === 1) return "Переважно ясно";
  if (code === 2) return "Мінлива хмарність";
  if (code === 3) return "Хмарно";
  if ([45, 48].includes(code)) return "Туман";
  if ([51, 53, 55, 56, 57].includes(code)) return "Мряка";
  if ([61, 63, 65, 66, 67, 80, 81, 82].includes(code)) return "Дощ";
  if ([71, 73, 75, 77, 85, 86].includes(code)) return "Сніг";
  if ([95, 96, 99].includes(code)) return "Гроза";
  return "Погода";
}


export function createWeatherIcon(code) {
  if (code === 0 || code === 1) {
    return createSvgIcon([
      ["circle", {cx: 12, cy: 12, r: 4}],
      ["path", {d: "M12 2v2"}],
      ["path", {d: "M12 20v2"}],
      ["path", {d: "m4.9 4.9 1.4 1.4"}],
      ["path", {d: "m17.7 17.7 1.4 1.4"}],
      ["path", {d: "M2 12h2"}],
      ["path", {d: "M20 12h2"}],
      ["path", {d: "m6.3 17.7-1.4 1.4"}],
      ["path", {d: "m19.1 4.9-1.4 1.4"}]
    ], 16);
  }
  if (code === 2) {
    return createSvgIcon([
      ["path", {d: "M12 2v2"}],
      ["path", {d: "m4.9 4.9 1.4 1.4"}],
      ["path", {d: "M20 12h2"}],
      ["path", {d: "m19.1 4.9-1.4 1.4"}],
      ["path", {d: "M15.9 10a4 4 0 0 0-7.7-1"}],
      ["path", {d: "M17.5 21H7a4 4 0 0 1-.4-7.98A5.5 5.5 0 0 1 17 12a3.5 3.5 0 0 1 .5 9Z"}]
    ], 16);
  }
  if ([61, 63, 65, 66, 67, 80, 81, 82, 51, 53, 55, 56, 57].includes(code)) {
    return createSvgIcon([
      ["path", {d: "M4 14.9A7 7 0 1 1 15.7 8h1.8a4.5 4.5 0 0 1 2.5 8.2"}],
      ["path", {d: "M8 19v2"}],
      ["path", {d: "M12 19v2"}],
      ["path", {d: "M16 19v2"}]
    ], 16);
  }
  if ([71, 73, 75, 77, 85, 86].includes(code)) {
    return createSvgIcon([
      ["path", {d: "M4 14.9A7 7 0 1 1 15.7 8h1.8a4.5 4.5 0 0 1 2.5 8.2"}],
      ["path", {d: "M8 19h.01"}],
      ["path", {d: "M12 21h.01"}],
      ["path", {d: "M16 19h.01"}]
    ], 16);
  }
  if ([95, 96, 99].includes(code)) {
    return createSvgIcon([
      ["path", {d: "M4 14.9A7 7 0 1 1 15.7 8h1.8a4.5 4.5 0 0 1 2.5 8.2"}],
      ["path", {d: "m13 13-3 5h4l-2 4"}]
    ], 16);
  }
  return createSvgIcon([
    ["path", {d: "M17.5 19H7a5 5 0 0 1-.4-9.98A6 6 0 0 1 18 11a4 4 0 0 1-.5 8Z"}]
  ], 16);
}


export function placeName(activity) {
  return typeof activity === "string" ? activity : activity.place_name;
}


export function buildPlaceLookup(liveInfo) {
  const lookup = new Map();
  for (const place of [...(liveInfo?.attractions || []), ...(liveInfo?.accommodations || [])]) {
    if (place?.name) lookup.set(place.name.toLocaleLowerCase("uk-UA"), place);
    if (place?.local_name) lookup.set(place.local_name.toLocaleLowerCase("uk-UA"), place);
  }
  return lookup;
}


export function resolvePlaceNames(activity, placesByName) {
  const raw = placeName(activity) || "";
  const matched = placesByName?.get(raw.toLocaleLowerCase("uk-UA"));
  const searchName = matched?.local_name || raw;
  const rawUk = (typeof activity !== "string" && activity.place_name_uk)
    ? activity.place_name_uk.trim()
    : (matched?.name_uk || (matched?.local_name && matched.name !== matched.local_name ? matched.name : ""));
  const translationUk = (
    rawUk && rawUk.toLocaleLowerCase("uk-UA") !== searchName.toLocaleLowerCase("uk-UA")
  ) ? rawUk : "";
  return {searchName, translationUk};
}


export function formatPlaceLabel(activity, placesByName) {
  const {searchName, translationUk} = resolvePlaceNames(activity, placesByName);
  return translationUk ? `${searchName} (${translationUk})` : searchName;
}


export function directionsUrl(day, destination, placesByName) {
  const places = day.activities
    .map((activity) => resolvePlaceNames(activity, placesByName).searchName)
    .filter(Boolean);
  const url = new URL("https://www.google.com/maps/dir/");
  url.searchParams.set("api", "1");
  url.searchParams.set("origin", `${places[0]}, ${destination}`);
  url.searchParams.set("destination", `${places[places.length - 1]}, ${destination}`);
  if (places.length > 2) {
    url.searchParams.set(
      "waypoints",
      places.slice(1, -1).map((place) => `${place}, ${destination}`).join("|")
    );
  }
  url.searchParams.set("travelmode", "walking");
  return url.toString();
}


export function buildPackingItems(plan) {
  const items = [
    "Паспорт / документи та копії бронювань",
    "Зарядний пристрій і кабель для смартфона",
    "Базова аптечка та пластирі для прогулянок",
    "Зручне взуття для ходьби"
  ];
  if (plan.days.length >= 4) items.push("Павербанк для навігації протягом дня");
  const weatherList = plan.live_info?.weather || [];
  const climate = plan.live_info?.climate_summary;
  const hasRain = weatherList.some(
    (day) => (day.precipitation_probability ?? 0) >= 40
      || [51, 53, 55, 61, 63, 65, 80, 81, 82, 95, 96, 99].includes(day.weather_code)
  );
  const hasCold = weatherList.some((day) => (day.temperature_min ?? 99) <= 9)
    || (climate && climate.average_temperature_min <= 9);
  const hasWarm = weatherList.some((day) => (day.temperature_max ?? -99) >= 24)
    || (climate && climate.average_temperature_max >= 24);
  const hasHighUv = weatherList.some((day) => (day.uv_index_max ?? 0) >= 6);
  if (hasRain) items.push("Парасоля або легкий дощовик");
  if (hasCold) items.push("Тепла куртка, шарф і термошар");
  if (hasWarm || hasHighUv) items.push("Сонцезахисні окуляри, крем SPF і головний убір");
  if (plan.live_info?.country_code && plan.live_info.country_code !== "UA") {
    items.push("Банківська картка / резервна готівка та роумінг або eSIM");
  }
  return items;
}

