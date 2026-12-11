// Renderuje przebieg trasy, przystanki i pozycje GPS na interaktywnej mapie.
const data = JSON.parse(document.getElementById("mapdata").textContent);
const map = L.map("map", {preferCanvas: true}).setView([51.108,17.032],12);
L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
  maxZoom: 19, attribution: '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'
}).addTo(map);
if (data.path.length) L.polyline(data.path,{color:"#af2031",weight:4}).addTo(map);
for(const [lat,lon,label,id] of data.points){
  const popup = document.createElement("div");
  popup.textContent=label;
  if (data.gps) {
    const link = document.createElement("a");
    link.href = "/gps?archive=1&vehicle=" + encodeURIComponent(id);
    link.textContent = "Historia położeń pojazdu " + id;
    popup.append(document.createElement("br"), link);
  } else {
    const link = document.createElement("a");
    link.href="/?stop="+encodeURIComponent(id);
    link.textContent="Pokaż odjazdy: "+label;
    popup.append(document.createElement("br"),link);
  }
  L.circleMarker([lat,lon],{radius:data.gps?6:4,color:"#074965",weight:1,fillColor:data.gps?"#ffb323":"#fff",fillOpacity:1}).bindPopup(popup).addTo(map);
}
const coords = [...data.points.map(p=>p.slice(0,2)),...data.path];
if(coords.length) map.fitBounds(L.latLngBounds(coords),{padding:[18,18],maxZoom:16});
