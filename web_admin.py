import ipaddress
import json
import re
import logging
import mimetypes
import threading
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from radio_browser import (
    RadioBrowserUnavailable,
    build_station,
    search_logical_stations,
    select_and_cache_logo,
)
from station_store import normalize_station_name, stable_station_id

import web_auth
from admin_password import COOKIE, SESSION_SECONDS, AdminPassword


LOGGER = logging.getLogger(__name__)
SEARCH_ERROR = "Die Sendersuche ist momentan nicht erreichbar. Bitte erneut versuchen."
ACTION_ERROR = "Die Aktion konnte nicht abgeschlossen werden. Bitte erneut versuchen."

PAGE_STYLE = """
* { box-sizing: border-box; }
body { margin: 0; background: #10141c; color: #f5f7fb; font-family: sans-serif; }
main { max-width: 920px; margin: auto; padding: 18px; }
h1 { font-size: 2rem; margin: 8px 0 20px; } h2 { margin-top: 30px; }
.search { display: flex; gap: 10px; }
.manual { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
.manual button { grid-column: 1 / -1; }
.hint { color: #c5ccda; }
input, select, button { min-height: 52px; border: 0; border-radius: 13px; font-size: 1.05rem; }
input, select { min-width: 0; flex: 1; padding: 0 15px; background: #fff; color: #111; }
button { padding: 9px 17px; background: #1769aa; color: #fff; font-weight: bold; cursor: pointer; }
button:disabled { background: #4a5260; color: #c6cad0; cursor: default; }
button.danger { background: #b6323b; } button.order { min-width: 56px; font-size: 1.35rem; background: #334258; }
.card { display: flex; align-items: center; gap: 14px; margin: 12px 0; padding: 13px;
        background: #1a2230; border: 1px solid #2b374a; border-radius: 16px; }
.logo { flex: 0 0 72px; width: 72px; height: 72px; border-radius: 12px; object-fit: contain; background: #273247; }
.placeholder { display: flex; align-items: center; justify-content: center; padding: 6px;
               color: #fff; font-weight: bold; text-align: center; overflow: hidden; }
.name { flex: 1; min-width: 0; font-size: 1.22rem; font-weight: bold; overflow-wrap: anywhere; }
.actions { display: flex; gap: 8px; }
.message { padding: 13px; border-radius: 12px; background: #214d36; }
.message.error { background: #6e2930; } .hidden { display: none; }
.guest-section { background: #1a2230; border: 1px solid #2b374a; border-radius: 16px; padding: 18px; margin-top: 10px; }
.guest-section h2 { margin-top: 0; }
.guest-row { display: flex; align-items: center; gap: 12px; margin: 10px 0; flex-wrap: wrap; }
.guest-row input { min-height: 44px; font-size: 1rem; }
.guest-status { padding: 6px 14px; border-radius: 8px; font-weight: bold; font-size: 0.95rem; }
.guest-status.active { background: #214d36; color: #7dffa8; }
.guest-status.inactive { background: #6e2930; color: #ffb3b3; }
.guest-warning { background: #4a3d1a; border: 1px solid #7a6a2a; border-radius: 10px; padding: 10px 14px; font-size: 0.9rem; color: #ffe066; margin-top: 10px; }
.guest-btn { min-height: 44px; font-size: 1rem; padding: 6px 18px; }
.guest-btn.toggle { background: #7656b5; }
.guest-btn.toggle.disabled { background: #4a5260; }
.user-list { display: grid; gap: 10px; margin-top: 14px; }
.user-card { display: flex; align-items: center; gap: 10px; padding: 12px; background: #121925; border-radius: 12px; }
.user-card .name { font-size: 1.05rem; }
.user-card .guest-status { margin: 0; }
@media (max-width: 600px) {
  main { padding: 12px; } h1 { font-size: 1.55rem; }
  .card { align-items: stretch; flex-wrap: wrap; } .name { align-self: center; font-size: 1.1rem; }
  .actions { flex-basis: 100%; } .actions button { flex: 1; } .search { flex-direction: column; }
}
"""

USER_SCRIPT = r"""
let loginStatus=null;
function setMessage(text,isError=false){
  message.textContent=text; message.classList.toggle('hidden',!text);
  message.classList.toggle('error',Boolean(text)&&isError);
}
function placeholder(name){
  const tile=document.createElement('div'); tile.className='logo placeholder';
  tile.textContent=name.split(/\s+/).filter(Boolean).slice(0,3).map(word=>word[0]).join('').toUpperCase()||'RADIO';
  return tile;
}
function logo(source,name){
  if(!source)return placeholder(name); const image=document.createElement('img');
  image.className='logo'; image.alt=''; image.src=source;
  image.addEventListener('error',()=>image.replaceWith(placeholder(name)),{once:true}); return image;
}
function cardBase(item){
  const card=document.createElement('article'); card.className='card';
  card.append(logo(item.logo_url||item.favicon||'',item.name));
  const name=document.createElement('div'); name.className='name'; name.textContent=item.name; card.append(name); return card;
}
async function requestJson(url,options={}){
  if(!loginStatus){try{loginStatus=await fetch('__PREFIX__/api/login-status').then(r=>r.json());}catch(_){loginStatus={};}}
  if(options.method==='POST'&&loginStatus.csrf_token){
    options.headers=Object.assign({},options.headers,{'X-CSRF-Token':loginStatus.csrf_token});
  }
  const response=await fetch(url,Object.assign({cache:'no-store'},options));
  if(response.redirected||response.status===302){window.location.href=response.url;throw new Error('Redirect');}
  let data={}; try{data=await response.json();}catch(_){}
  if(!response.ok||data.ok===false)throw new Error(data.error||'__ACTION_ERROR__'); return data;
}
function actionButton(text,className,disabled,handler){
  const button=document.createElement('button'); button.type='button'; button.textContent=text;
  button.className=className; button.disabled=disabled; button.addEventListener('click',()=>handler(button)); return button;
}
function renderStations(stations){
  existingKeys=new Set(stations.map(station=>station.key)); const fragment=document.createDocumentFragment();
  existingLogos=new Map(stations.map(station=>[station.key,station.logo_url||'']));
  stations.forEach((station,index)=>{
    const card=cardBase(station), actions=document.createElement('div'); actions.className='actions';
    const up=actionButton('↑','order',index===0,b=>mutate(b,'__PREFIX__/api/move',{id:station.id,direction:'up'}));
    up.setAttribute('aria-label','Nach oben');
    const down=actionButton('↓','order',index===stations.length-1,b=>mutate(b,'__PREFIX__/api/move',{id:station.id,direction:'down'}));
    down.setAttribute('aria-label','Nach unten');
    const startup=actionButton(station.startup?"Startsender ✓":"Als Startsender","",station.startup,
      b=>mutate(b,"__PREFIX__/api/startup",{id:station.id}));
    const remove=actionButton('Löschen','danger',stations.length<=1,b=>{
      if(window.confirm('Sender wirklich löschen?'))mutate(b,'__PREFIX__/api/delete',{id:station.id});
    });
    actions.append(up,down,startup,remove); card.append(actions); fragment.append(card);
  });
  stationList.replaceChildren(fragment); if(latestResults.length)renderSearchResults(latestResults);
}
function renderSearchResults(results){
  latestResults=results; const fragment=document.createDocumentFragment();
  if(!results.length){const empty=document.createElement('p');empty.textContent='Keine passenden Sender gefunden.';fragment.append(empty);}
  results.forEach(result=>{
    const present=existingKeys.has(result.key), shown=Object.assign({},result);
    if(present&&existingLogos.get(result.key))shown.logo_url=existingLogos.get(result.key);
    const card=cardBase(shown);
    const add=actionButton(present?'Bereits vorhanden':'Hinzufügen','',present,
      b=>mutate(b,'__PREFIX__/api/add',{query:currentQuery,key:result.key},true));
    card.append(add); fragment.append(card); fragment.append(card);
  });
  searchResults.replaceChildren(fragment); searchSection.classList.remove('hidden');
}
async function refreshStations(showErrors=false){
  try{const data=await requestJson('__PREFIX__/api/stations');renderStations(data.stations);}
  catch(error){if(showErrors)throw error;}
}
async function runSearch(query){
  currentQuery=query.trim(); if(!currentQuery)return;
  radioDeLink.href="https://www.radio.de/search?query="+encodeURIComponent(currentQuery);
  searchButton.disabled=true; searchInput.disabled=true; searchButton.textContent='Suche …';
  try{const data=await requestJson('__PREFIX__/api/search?q='+encodeURIComponent(currentQuery));
      await refreshStations(false);renderSearchResults(data.results);setMessage('');}
  catch(_){setMessage('__SEARCH_ERROR__',true);}
  finally{searchButton.disabled=false;searchInput.disabled=false;searchButton.textContent='Suchen';}
}
async function mutate(button,path,values,refreshSearch=false){
  button.disabled=true;
  try{
    const body=new URLSearchParams(values);
    const data=await requestJson(path,{method:'POST',headers:{'Content-Type':'application/x-www-form-urlencoded;charset=UTF-8'},body:body.toString()});
    await refreshStations(true); if(refreshSearch&&currentQuery)await runSearch(currentQuery);
    setMessage(data.message||'Änderung gespeichert.');
    if(data.personal_created&&!personalNotified){
      setMessage('Persönliche Kopie erstellt. Änderungen werden lokal gespeichert.',false);
      personalNotified=true;
    }
  }catch(error){if(error.message!=='Redirect')setMessage(error.message||'__ACTION_ERROR__',true);}
  finally{button.disabled=false;}
}
let currentQuery='', latestResults=[], existingKeys=new Set(), existingLogos=new Map(), personalNotified=false;
const searchInput=document.getElementById('searchInput'), searchButton=document.getElementById('searchButton');
const searchSection=document.getElementById('searchSection'), searchResults=document.getElementById('searchResults');
const stationList=document.getElementById('stationList');
const manualForm=document.getElementById("manualForm"), manualButton=document.getElementById("manualButton");
const radioDeLink=document.getElementById("radioDeLink");
searchForm.addEventListener('submit',event=>{event.preventDefault();runSearch(searchInput.value);});
manualForm.addEventListener("submit",async event=>{
  event.preventDefault(); manualButton.disabled=true;
  try{
    const body=new URLSearchParams(new FormData(manualForm));
    const data=await requestJson("__PREFIX__/api/add-manual",{method:"POST",headers:{"Content-Type":"application/x-www-form-urlencoded;charset=UTF-8"},body:body.toString()});
    manualForm.reset(); await refreshStations(true); setMessage(data.message||"Sender gespeichert.");
    if(data.personal_created&&!personalNotified){
      setMessage('Persönliche Kopie erstellt. Änderungen werden lokal gespeichert.',false);
      personalNotified=true;
    }
  }catch(error){if(error.message!=='Redirect')setMessage(error.message||"__ACTION_ERROR__",true);}
  finally{manualButton.disabled=false;}
});
requestJson('__PREFIX__/api/login-status').then(data=>{
  document.getElementById('user-info').textContent=data.username ? 'Angemeldet als '+data.username : '';
});
refreshStations(true).catch(()=>setMessage('__ACTION_ERROR__',true));
"""

ADMIN_SCRIPT = r"""
const searchInput=document.getElementById('searchInput'), searchButton=document.getElementById('searchButton');
const searchSection=document.getElementById('searchSection'), searchResults=document.getElementById('searchResults');
const stationList=document.getElementById('stationList');
const manualForm=document.getElementById("manualForm"), manualButton=document.getElementById("manualButton");
const radioDeLink=document.getElementById("radioDeLink");
const guestStatus=document.getElementById("guestStatus"), guestToggle=document.getElementById("guestToggle");
const guestNewPw=document.getElementById("guestNewPw"), guestConfirmPw=document.getElementById("guestConfirmPw");
const guestChangePw=document.getElementById("guestChangePw"), guestWarning=document.getElementById("guestWarning");
const userForm=document.getElementById('userForm'), userName=document.getElementById('userName');
const userPassword=document.getElementById('userPassword'), userAlbum=document.getElementById('userAlbum'), userList=document.getElementById('userList');
let currentQuery='', latestResults=[], existingKeys=new Set(), existingLogos=new Map(), guestEnabled=true, albums=[];

function setMessage(text,isError=false){
  message.textContent=text; message.classList.toggle('hidden',!text);
  message.classList.toggle('error',Boolean(text)&&isError);
}
function placeholder(name){
  const tile=document.createElement('div'); tile.className='logo placeholder';
  tile.textContent=name.split(/\s+/).filter(Boolean).slice(0,3).map(word=>word[0]).join('').toUpperCase()||'RADIO';
  return tile;
}
function logo(source,name){
  if(!source)return placeholder(name); const image=document.createElement('img');
  image.className='logo'; image.alt=''; image.src=source;
  image.addEventListener('error',()=>image.replaceWith(placeholder(name)),{once:true}); return image;
}
function cardBase(item){
  const card=document.createElement('article'); card.className='card';
  card.append(logo(item.logo_url||item.favicon||'',item.name));
  const name=document.createElement('div'); name.className='name'; name.textContent=item.name; card.append(name); return card;
}
async function requestJson(url,options={}){
  const response=await fetch(url,Object.assign({cache:'no-store'},options)); let data={};
  try{data=await response.json();}catch(_){ }
  if(!response.ok||data.ok===false)throw new Error(data.error||'__ACTION_ERROR__'); return data;
}
function actionButton(text,className,disabled,handler){
  const button=document.createElement('button'); button.type='button'; button.textContent=text;
  button.className=className; button.disabled=disabled; button.addEventListener('click',()=>handler(button)); return button;
}
function renderStations(stations){
  existingKeys=new Set(stations.map(station=>station.key)); const fragment=document.createDocumentFragment();
  existingLogos=new Map(stations.map(station=>[station.key,station.logo_url||'']));
  stations.forEach((station,index)=>{
    const card=cardBase(station), actions=document.createElement('div'); actions.className='actions';
    const up=actionButton('↑','order',index===0,b=>mutate(b,'__PREFIX__/api/move',{id:station.id,direction:'up'}));
    up.setAttribute('aria-label','Nach oben');
    const down=actionButton('↓','order',index===stations.length-1,b=>mutate(b,'__PREFIX__/api/move',{id:station.id,direction:'down'}));
    down.setAttribute('aria-label','Nach unten');
    const startup=actionButton(station.startup?"Startsender ✓":"Als Startsender","",station.startup,
      b=>mutate(b,"__PREFIX__/api/startup",{id:station.id}));
    const remove=actionButton('Löschen','danger',stations.length<=1,b=>{
      if(window.confirm('Sender wirklich löschen?'))mutate(b,'__PREFIX__/api/delete',{id:station.id});
    });
    actions.append(up,down,startup,remove); card.append(actions); fragment.append(card);
  });
  stationList.replaceChildren(fragment); if(latestResults.length)renderSearchResults(latestResults);
}
function renderSearchResults(results){
  latestResults=results; const fragment=document.createDocumentFragment();
  if(!results.length){const empty=document.createElement('p');empty.textContent='Keine passenden Sender gefunden.';fragment.append(empty);}
  results.forEach(result=>{
    const present=existingKeys.has(result.key), shown=Object.assign({},result);
    if(present&&existingLogos.get(result.key))shown.logo_url=existingLogos.get(result.key);
    const card=cardBase(shown);
    const add=actionButton(present?'Bereits vorhanden':'Hinzufügen','',present,
      b=>mutate(b,'__PREFIX__/api/add',{query:currentQuery,key:result.key},true));
    card.append(add); fragment.append(card); fragment.append(card);
  });
  searchResults.replaceChildren(fragment); searchSection.classList.remove('hidden');
}
async function refreshStations(showErrors=false){
  try{const data=await requestJson('__PREFIX__/api/stations');renderStations(data.stations);}
  catch(error){if(showErrors)throw error;}
}
async function runSearch(query){
  currentQuery=query.trim(); if(!currentQuery)return;
  radioDeLink.href="https://www.radio.de/search?query="+encodeURIComponent(currentQuery);
  searchButton.disabled=true; searchInput.disabled=true; searchButton.textContent='Suche …';
  try{const data=await requestJson('__PREFIX__/api/search?q='+encodeURIComponent(currentQuery));
      await refreshStations(false);renderSearchResults(data.results);setMessage('');}
  catch(_){setMessage('__SEARCH_ERROR__',true);}
  finally{searchButton.disabled=false;searchInput.disabled=false;searchButton.textContent='Suchen';}
}
async function mutate(button,path,values,refreshSearch=false){
  button.disabled=true;
  try{
    const body=new URLSearchParams(values);
    const data=await requestJson(path,{method:'POST',headers:{'Content-Type':'application/x-www-form-urlencoded;charset=UTF-8'},body:body.toString()});
    await refreshStations(true); if(refreshSearch&&currentQuery)await runSearch(currentQuery);
    setMessage(data.message||'Änderung gespeichert.');
  }catch(error){setMessage(error.message||'__ACTION_ERROR__',true);}
  finally{button.disabled=false;}
}
async function refreshGuestStatus(){
  try{
    const data=await requestJson('__PREFIX__/api/web-auth');
    guestEnabled=Boolean(data.guest_enabled);
    guestStatus.textContent=guestEnabled?'Gastzugang aktiviert':'Gastzugang deaktiviert';
    guestStatus.className='guest-status '+(guestEnabled?'active':'inactive');
    guestToggle.textContent=guestEnabled?'Deaktivieren':'Aktivieren';
    guestWarning.classList.toggle('hidden',!data.default_password);
    renderUsers(data.users||[]);
  }catch(error){
    guestSection.classList.add('hidden');
    console.warn('Web-Player-Zugang nicht verfügbar:',error);
  }
}
function albumSelect(selected){
  const select=document.createElement('select');select.setAttribute('aria-label','Immich-Album');
  albums.forEach(album=>{const option=document.createElement('option');option.value=album;option.textContent=album;option.selected=album===selected;select.append(option);});
  if(selected&&!albums.includes(selected)){const option=document.createElement('option');option.value=selected;option.textContent=selected;option.selected=true;select.append(option);}
  return select;
}
function renderUsers(users){
  const fragment=document.createDocumentFragment();
  if(!users.length){const empty=document.createElement('p');empty.className='hint';empty.textContent='Noch keine persönlichen Benutzer angelegt.';fragment.append(empty);}
  users.forEach(user=>{
    const card=document.createElement('div');card.className='user-card';
    const name=document.createElement('div');name.className='name';name.textContent=user.username;
    const status=document.createElement('span');status.className='guest-status '+(user.enabled?'active':'inactive');status.textContent=user.enabled?'Aktiv':'Gesperrt';
    const album=albumSelect(user.immich_album||'WEB Radio');
    album.addEventListener('change',()=>changeUser(album,'album',user.username,{album:album.value}));
    const toggle=actionButton(user.enabled?'Sperren':'Aktivieren','guest-btn toggle',false,b=>changeUser(b,'toggle',user.username,{enabled:String(!user.enabled)}));
    const remove=actionButton('Löschen','danger',false,b=>{if(window.confirm('Benutzer „'+user.username+'“ wirklich löschen?'))changeUser(b,'delete',user.username);});
    card.append(name,status,album,toggle,remove);fragment.append(card);
  });
  userList.replaceChildren(fragment);
}
async function changeUser(button,action,username,extra={}){
  button.disabled=true;
  try{
    const body=new URLSearchParams(Object.assign({username},extra));
    const data=await requestJson('__PREFIX__/api/web-auth/users/'+action,{method:'POST',headers:{'Content-Type':'application/x-www-form-urlencoded;charset=UTF-8'},body:body.toString()});
    setMessage(data.message||'Benutzer aktualisiert.');await refreshGuestStatus();
  }catch(error){setMessage(error.message,true);}
  finally{button.disabled=false;}
}
userForm.addEventListener('submit',async event=>{
  event.preventDefault();const button=document.getElementById('userAdd');button.disabled=true;
  try{
    const body=new URLSearchParams({username:userName.value,password:userPassword.value,album:userAlbum.value});
    const data=await requestJson('__PREFIX__/api/web-auth/users/add',{method:'POST',headers:{'Content-Type':'application/x-www-form-urlencoded;charset=UTF-8'},body:body.toString()});
    userForm.reset();setMessage(data.message||'Benutzer angelegt.');await refreshGuestStatus();
  }catch(error){setMessage(error.message,true);}
  finally{button.disabled=false;}
});
async function refreshAlbums(){
  albums=['WEB Radio'];
  try{
    const data=await requestJson('__PREFIX__/api/web-auth/albums');albums=data.albums||albums;
    if(!albums.includes('WEB Radio'))albums.unshift('WEB Radio');
  }catch(error){setMessage('Immich-Alben konnten nicht geladen werden: '+error.message,true);}
  userAlbum.replaceChildren(...albums.map(album=>{const option=document.createElement('option');option.value=album;option.textContent=album;return option;}));
  await refreshGuestStatus();
}
guestToggle.addEventListener('click',async()=>{
  guestToggle.disabled=true;
  try{
    const body=new URLSearchParams({enabled:String(!guestEnabled)});
    const data=await requestJson('__PREFIX__/api/web-auth/toggle',{method:'POST',headers:{'Content-Type':'application/x-www-form-urlencoded;charset=UTF-8'},body:body.toString()});
    setMessage(data.message||'Gastzugang aktualisiert.'); await refreshGuestStatus();
  }catch(error){setMessage(error.message,true);}
  finally{guestToggle.disabled=false;}
});
guestChangePw.addEventListener('click',async()=>{
  const password=guestNewPw.value, confirmation=guestConfirmPw.value;
  if(password.length<4){setMessage('Das neue Passwort muss mindestens vier Zeichen lang sein.',true);return;}
  if(password!==confirmation){setMessage('Die Passwörter stimmen nicht überein.',true);return;}
  guestChangePw.disabled=true;
  try{
    const body=new URLSearchParams({password,confirmation});
    const data=await requestJson('__PREFIX__/api/web-auth/password',{method:'POST',headers:{'Content-Type':'application/x-www-form-urlencoded;charset=UTF-8'},body:body.toString()});
    guestNewPw.value='';guestConfirmPw.value='';setMessage(data.message||'Passwort geändert.');await refreshGuestStatus();
  }catch(error){setMessage(error.message,true);}
  finally{guestChangePw.disabled=false;}
});
searchForm.addEventListener('submit',event=>{event.preventDefault();runSearch(searchInput.value);});
manualForm.addEventListener("submit",async event=>{
  event.preventDefault(); manualButton.disabled=true;
  try{
    const body=new URLSearchParams(new FormData(manualForm));
    const data=await requestJson("__PREFIX__/api/add-manual",{method:"POST",headers:{"Content-Type":"application/x-www-form-urlencoded;charset=UTF-8"},body:body.toString()});
    manualForm.reset(); await refreshStations(true); setMessage(data.message||"Sender gespeichert.");
  }catch(error){setMessage(error.message||"__ACTION_ERROR__",true);}
  finally{manualButton.disabled=false;}
});
refreshStations(true).catch(()=>setMessage('__ACTION_ERROR__',true));
refreshAlbums();
window.setInterval(()=>refreshStations(false),5000);
"""

PAGE_TEMPLATE_ADMIN = """<!doctype html><html lang="de"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Webradio-Sender</title><style>__STYLE__</style></head><body><main>
<h1>Webradio-Sender verwalten</h1>
<p><a href="/tv" style="color:#8fc9ff">Diashow auf dem Fernseher</a></p>
<p id="message" class="message hidden" role="status"></p>
<form class="search" id="searchForm">
<input id="searchInput" placeholder="Sender suchen" aria-label="Sender suchen" required autofocus>
<button id="searchButton" type="submit">Suchen</button></form>
<p class="hint">Weltweite Suche. Falls ein Sender fehlt: <a id="radioDeLink" href="https://www.radio.de/" target="_blank" rel="noopener">bei radio.de suchen</a> und unten manuell eintragen.</p>
<section id="searchSection" class="hidden"><h2>Suchergebnisse</h2><div id="searchResults"></div></section>
<section><h2>Sender manuell hinzufügen</h2><form class="manual" id="manualForm">
<input name="name" placeholder="Sendername" required>
<input name="audio_url" type="url" placeholder="Stream-URL (http/https)" required>
<input name="metadata_url" type="url" placeholder="Metadaten-URL (optional)">
<input name="logo_url" type="url" placeholder="Logo-URL (optional)">
<button id="manualButton" type="submit">Manuell speichern</button></form></section>
<section><h2>Gespeicherte Sender</h2><div id="stationList"></div></section>
<section class="guest-section" id="guestSection">
<h2>Web-Player-Zugang</h2>
<p id="guestStatus" class="guest-status active">Gastzugang aktiviert</p>
<div class="guest-row">
<button id="guestToggle" class="guest-btn toggle" type="button">Deaktivieren</button>
</div>
<div class="guest-row">
<input id="guestNewPw" type="password" placeholder="Neues Passwort" autocomplete="new-password">
<input id="guestConfirmPw" type="password" placeholder="Passwort wiederholen" autocomplete="new-password">
<button id="guestChangePw" class="guest-btn" type="button">Passwort ändern</button>
</div>
<p id="guestWarning" class="guest-warning hidden">⚠ Das initiale Passwort „gast" ist noch aktiv und sollte für einen öffentlichen Zugang geändert werden.</p>
<h2>Erlaubte Benutzer</h2>
<form class="guest-row" id="userForm">
<input id="userName" name="username" placeholder="Benutzername" autocomplete="username" required>
<input id="userPassword" name="password" type="password" placeholder="Passwort (mind. 4 Zeichen)" autocomplete="new-password" minlength="4" required>
<select id="userAlbum" name="album" aria-label="Immich-Album" required><option>WEB Radio</option></select>
<button id="userAdd" class="guest-btn" type="submit">Benutzer anlegen</button>
</form>
<div id="userList" class="user-list"></div>
<p class="hint">Diese Einstellungen können nur aus einem privaten Netzwerk geändert werden.</p>
</section>
	<script>__SCRIPT__</script></main></body></html>"""

PAGE_TEMPLATE_USER = """<!doctype html><html lang="de"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Webradio-Sender</title><style>__STYLE__</style></head><body><main>
<h1>Webradio-Sender</h1>
<p><a href="/">Zurück zum Web-Player</a></p>
<p id="user-info" class="hint"></p>
<p id="message" class="message hidden" role="status"></p>
<form class="search" id="searchForm">
<input id="searchInput" placeholder="Sender suchen" aria-label="Sender suchen" required autofocus>
<button id="searchButton" type="submit">Suchen</button></form>
<p class="hint">Weltweite Suche. Falls ein Sender fehlt: <a id="radioDeLink" href="https://www.radio.de/" target="_blank" rel="noopener">bei radio.de suchen</a> und unten manuell eintragen.</p>
<section id="searchSection" class="hidden"><h2>Suchergebnisse</h2><div id="searchResults"></div></section>
<section><h2>Sender manuell hinzufügen</h2><form class="manual" id="manualForm">
<input name="name" placeholder="Sendername" required>
<input name="audio_url" type="url" placeholder="Stream-URL (http/https)" required>
<input name="metadata_url" type="url" placeholder="Metadaten-URL (optional)">
<input name="logo_url" type="url" placeholder="Logo-URL (optional)">
<button id="manualButton" type="submit">Manuell speichern</button></form></section>
<section><h2>Gespeicherte Sender</h2><div id="stationList"></div></section>
<script>__SCRIPT__</script></main></body></html>"""


# Ohne Anmeldung erreichbar: Diashow schalten und blättern, sonst nichts.
PUBLIC_GET = {"/tv", "/login", "/api/slideshow"}
PUBLIC_POST = {"/login", "/api/slideshow", "/api/slideshow/step"}
LOGIN_PAGE = """<!doctype html>
<html lang="de"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Anmelden</title>
<style>
body { margin:0; min-height:100vh; display:flex; flex-direction:column; align-items:center;
  justify-content:center; background:#111418; color:#f5f7fb; font-family:system-ui,sans-serif; }
form { width:min(80vw,340px); display:flex; flex-direction:column; gap:18px; }
h1 { font-size:1.6rem; margin:0; }
input, button { min-height:60px; border-radius:16px; font-size:1.2rem; box-sizing:border-box; width:100%; }
input { border:2px solid #4a586d; background:#1a2230; color:#fff; padding:0 16px; margin-top:8px; }
button { border:0; background:#1769aa; color:#fff; font-weight:bold; }
p { margin:0; color:#ffb4b4; }
</style></head><body>
<form method="post" action="/login">
<h1>Radio-Verwaltung</h1>
<p role="alert">__MESSAGE__</p>
<label>Passwort<input type="password" name="password" autocomplete="current-password" required autofocus></label>
<input type="hidden" name="to" value="__TO__">
<button>Anmelden</button>
</form></body></html>
"""
ALBUM_ID = re.compile(r"[0-9a-fA-F-]{36}")
SLIDESHOW_PAGE = """<!doctype html>
<html lang="de"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Diashow auf dem Fernseher</title>
<style>
body { margin:0; min-height:100vh; display:flex; flex-direction:column; align-items:center;
  justify-content:safe center; gap:24px; padding:24px 0; box-sizing:border-box; background:#111418; color:#f5f7fb;
  font-family:system-ui,sans-serif; text-align:center; }
h1 { font-size:1.6rem; margin:0 16px; }
button { width:min(80vw,340px); min-height:120px; border:0; border-radius:28px; color:#fff;
  background:#1769aa; font-size:1.7rem; font-weight:bold; }
button.on { background:#c52f3c; }
button:disabled { background:#334258; }
.steps { display:flex; gap:16px; width:min(80vw,340px); }
.steps button { min-height:84px; font-size:1.2rem; background:#287a58; }
details { width:min(88vw,420px); text-align:left; }
summary { padding:14px 0; font-size:1.2rem; font-weight:bold; cursor:pointer; }
label { display:flex; align-items:center; gap:14px; min-height:48px; border-top:1px solid #334258; }
label[hidden] { display:none; }
label input { width:26px; height:26px; flex:none; }
label span { flex:1; overflow-wrap:anywhere; }
label small { color:#c5ccda; }
#list a { display:block; padding:14px 0; color:#8fc9ff; font-size:1.2rem; }
#apply { width:100%; min-height:72px; margin:14px 0 28px; font-size:1.3rem; }
p { margin:0 16px; color:#c5ccda; font-size:1.1rem; min-height:1.5em; }
</style></head><body>
<h1>Diashow auf dem Fernseher</h1>
<button id="switch" disabled>…</button>
<p id="status" role="status"></p>
<div class="steps">
<button id="back" disabled>◀ Zurück</button>
<button id="next" disabled>Nächstes ▶</button>
</div>
<details id="albums"><summary>Alben auswählen</summary>
<label id="orderRow" hidden><input type="checkbox" id="order"><span>Chronologisch zeigen<br>
<small>nach Aufnahmezeit, sonst zufällig</small></span></label>
<div id="list">Alben werden geladen …</div>
<button id="apply" disabled>Übernehmen</button>
</details>
<script>
const button = document.getElementById("switch"), status = document.getElementById("status");
const back = document.getElementById("back"), next = document.getElementById("next");
const order = document.getElementById("order"), orderRow = document.getElementById("orderRow");
const list = document.getElementById("list"), apply = document.getElementById("apply");
let running = false, busy = false;
const send = async (path, fields) => {
  const answer = await fetch(path, {method: "POST", body: new URLSearchParams(fields)});
  if (!answer.ok) throw new Error(answer.status);
};
const step = direction => send("/api/slideshow/step", {direction}).catch(refresh);
back.onclick = () => step("-1");
next.onclick = () => step("1");
const chosen = () => [...list.querySelectorAll("input:checked")].map(box => ["album", box.value]);
document.getElementById("albums").ontoggle = async event => {
  if (!event.target.open) return;
  apply.disabled = orderRow.hidden = true; apply.textContent = "Übernehmen";
  list.textContent = "Alben werden geladen …";
  try {
    const response = await fetch("/api/slideshow/albums", {cache: "no-store"});
    if (response.status === 401) {
      const link = document.createElement("a");
      link.href = "/login?to=/tv"; link.textContent = "Zum Auswählen anmelden";
      list.replaceChildren(link);
      return;
    }
    const answer = await response.json();
    if (!answer.ok) throw new Error(answer.error);
    list.replaceChildren(...answer.albums.map(album => {
      const label = document.createElement("label"), box = document.createElement("input");
      const name = document.createElement("span"), count = document.createElement("small");
      box.type = "checkbox"; box.value = album.id; box.checked = album.selected;
      name.textContent = album.name; count.textContent = album.count;
      label.append(box, name, count);
      return label;
    }));
    order.checked = answer.chronological; orderRow.hidden = false;
  } catch (error) { list.textContent = "Die Alben sind gerade nicht erreichbar."; }
};
list.onchange = order.onchange = () => { apply.disabled = !chosen().length; apply.textContent = "Übernehmen"; };
apply.onclick = async () => {
  apply.disabled = true;
  try {
    await send("/api/slideshow/albums",
      [...chosen(), ["order", order.checked ? "time" : "random"]]);
    apply.textContent = "Übernommen ✓";
  } catch (error) { apply.textContent = "Fehler, bitte noch mal"; apply.disabled = false; }
};
async function refresh() {
  try {
    const state = await (await fetch("/api/slideshow", {cache: "no-store"})).json();
    if (busy) return;
    running = state.running;
    button.disabled = !state.available;
    back.disabled = next.disabled = !running;
    button.className = running ? "on" : "";
    button.textContent = running ? "Ausschalten" : "Einschalten";
    status.textContent = !state.available ? "Gerade läuft Fernsehen."
      : running ? "Die Diashow läuft." : "Die Diashow ist aus.";
  } catch (error) {
    button.disabled = back.disabled = next.disabled = true;
    status.textContent = "Der Player ist gerade nicht erreichbar.";
  }
}
button.onclick = async () => {
  busy = true; button.disabled = true; status.textContent = "Einen Moment …";
  try {
    await fetch("/api/slideshow", {method: "POST", body: new URLSearchParams({on: running ? "0" : "1"})});
    await new Promise(done => setTimeout(done, 1200));
  } catch (error) {}
  busy = false; refresh();
};
refresh(); setInterval(refresh, 3000);
</script></body></html>
""".encode("utf-8")


def page_html(user_page=False):
    """Generate admin page HTML.

    Args:
        user_page: When True, omit guest section, use CSRF-aware requests,
                   show login info, and prefix paths with /admin.
    """
    is_user = bool(user_page)
    script = USER_SCRIPT if is_user else ADMIN_SCRIPT
    template = PAGE_TEMPLATE_USER if is_user else PAGE_TEMPLATE_ADMIN
    prefix = "/admin" if is_user else ""
    return (template.replace("__STYLE__", PAGE_STYLE)
            .replace("__SCRIPT__", script)
            .replace("__PREFIX__", prefix)
            .replace("__SEARCH_ERROR__", SEARCH_ERROR)
            .replace("__ACTION_ERROR__", ACTION_ERROR).encode("utf-8"))


class RadioAdminServer:
    def __init__(self, store, logo_dir, base_dir, on_change, host="0.0.0.0", port=8088,
                 auth_config_path=None, slideshow=None):
        # Objekt mit state() -> dict und switch(bool); None = kein Schalter.
        self.slideshow = slideshow
        self.store, self.logo_dir, self.base_dir = store, Path(logo_dir), Path(base_dir)
        self.on_change, self.host, self.port = on_change, host, port
        self.auth_config_path = Path(auth_config_path or self.base_dir / "web_auth_config.json")
        self.auth_config = web_auth.AuthConfig(self.auth_config_path)
        self.password = AdminPassword(self.base_dir / "admin_password.json")
        self.httpd = self.thread = None

    def start(self):
        self.httpd = ThreadingHTTPServer((self.host, self.port), self._handler_class())
        self.httpd.daemon_threads = True
        self.thread = threading.Thread(target=self.httpd.serve_forever,
                                       name="webradio-webverwaltung", daemon=True)
        self.thread.start()

    def stop(self):
        server, self.httpd = self.httpd, None
        if server is not None:
            server.shutdown(); server.server_close()
        thread, self.thread = self.thread, None
        if thread is not None and thread.is_alive():
            thread.join(timeout=2)

    def _handler_class(self, store_resolver=None, change_callback=None, user_page=False):
        """Factory returning an HTTP handler class.

        Args:
            store_resolver: Optional callable(handler, writable) -> store.
                When provided, Handler.get_store() delegates to it.
            change_callback: Optional callable(handler).
                When provided, Handler.changed() delegates to it.
            user_page: When True, serve a user-facing page without guest
                controls, deny mutations (404), deny /api/web-auth (404),
                and skip resolve_missing_logos side-effects.
        """
        owner = self

        class Handler(BaseHTTPRequestHandler):
            # --- store / change helpers ---

            def get_store(self, writable=False):
                if store_resolver is not None:
                    return store_resolver(self, writable)
                return owner.store

            def changed(self):
                if change_callback is not None:
                    change_callback(self)
                else:
                    owner.on_change()

            # --- Anmeldung ---

            def authorized(self):
                # Der Touchscreen am Pi selbst braucht kein Passwort.
                host = self.headers.get("Host", "").rsplit(":", 1)[0]
                if self.client_address[0] == "127.0.0.1" and host in ("127.0.0.1", "localhost"):
                    return True
                return owner.password.valid_token(web_auth._cookie_value(self, COOKIE))

            def allowed(self, path, public):
                if user_page or path in public or self.authorized():
                    return True
                if path == "/":
                    self.redirect("/login")
                else:
                    self.send_json({"ok": False, "error": "Bitte anmelden."}, status=401)
                return False

            def redirect(self, target, cookie=None):
                self.send_response(303)
                self.send_header("Location", target)
                if cookie is not None:
                    self.send_header("Set-Cookie", cookie)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def login_page(self, to, message=""):
                if not owner.password.is_set():
                    message = "Es ist noch kein Passwort festgelegt."
                self.send_html(LOGIN_PAGE.replace("__MESSAGE__", message)
                               .replace("__TO__", "/tv" if to == "/tv" else "/").encode("utf-8"))

            def login(self, form):
                to = "/tv" if form.get("to", [""])[0] == "/tv" else "/"
                address = self.client_address[0]
                if owner.password.limiter.is_blocked(address):
                    self.login_page(to, "Zu viele Versuche, bitte in fünf Minuten noch einmal.")
                elif owner.password.check(form.get("password", [""])[0]):
                    owner.password.limiter.record_success(address)
                    self.redirect(to, f"{COOKIE}={owner.password.token()}; Path=/; HttpOnly; "
                                      f"SameSite=Strict; Max-Age={SESSION_SECONDS}")
                else:
                    owner.password.limiter.record_failure(address)
                    self.login_page(to, "Das Passwort stimmt nicht.")

            # --- routing ---

            def do_GET(self):
                parsed = urllib.parse.urlsplit(self.path)
                query = urllib.parse.parse_qs(parsed.query)
                if not self.allowed(parsed.path, PUBLIC_GET):
                    return
                if parsed.path == "/login" and not user_page:
                    self.login_page(query.get("to", [""])[0])
                elif parsed.path == "/":
                    self.send_html(page_html(user_page=user_page))
                elif parsed.path == "/api/stations":
                    self.send_json({"ok": True, "stations": self.station_payload()})
                elif parsed.path == "/api/search":
                    self.api_search(query.get("q", [""])[0])
                elif parsed.path in ("/tv", "/api/slideshow", "/api/slideshow/albums"):
                    self.slideshow_get(parsed.path)
                elif parsed.path == "/api/login-status":
                    self.api_login_status()
                elif parsed.path == "/api/web-auth":
                    if user_page:
                        self.send_error(404)
                    else:
                        self.api_auth_status()
                elif parsed.path == "/api/web-auth/albums":
                    if user_page:
                        self.send_error(404)
                    else:
                        self.api_auth_albums()
                elif parsed.path.startswith("/assets/"):
                    self.serve_asset(urllib.parse.unquote(parsed.path[len("/assets/"):]))
                else:
                    self.send_error(404)

            def do_POST(self):
                parsed, form = urllib.parse.urlsplit(self.path), self.read_form()
                if user_page:
                    self.send_error(404)
                    return
                if not self.allowed(parsed.path, PUBLIC_POST):
                    return
                if parsed.path == "/login":
                    self.login(form)
                    return
                try:
                    if parsed.path == "/api/add":
                        station = build_station(form.get("query", [""])[0], form.get("key", [""])[0],
                                                owner.logo_dir, owner.base_dir)
                        self.get_store(writable=True).add_station(station)
                        self.changed()
                        self.send_json({"ok": True, "message": "Sender hinzugefügt."})
                    elif parsed.path == "/api/add-manual":
                        name = form.get("name", [""])[0].strip()
                        audio_url = form.get("audio_url", [""])[0].strip()
                        metadata_url = form.get("metadata_url", [""])[0].strip() or audio_url
                        logo_url = form.get("logo_url", [""])[0].strip()
                        if not name:
                            raise ValueError("Bitte einen Sendernamen eingeben.")
                        for label, url in (("Stream-URL", audio_url), ("Metadaten-URL", metadata_url)):
                            parsed_url = urllib.parse.urlsplit(url)
                            if parsed_url.scheme not in ("http", "https") or not parsed_url.netloc:
                                raise ValueError(label + " ist keine gültige HTTP-/HTTPS-Adresse.")
                        if logo_url:
                            parsed_logo = urllib.parse.urlsplit(logo_url)
                            if parsed_logo.scheme not in ("http", "https") or not parsed_logo.netloc:
                                raise ValueError("Die Logo-URL ist ungültig.")
                        logo_file = select_and_cache_logo(
                            name,
                            [{"favicon": logo_url}] if logo_url else [],
                            owner.logo_dir,
                            owner.base_dir,
                        )
                        self.get_store(writable=True).add_station({
                            "id": stable_station_id(name, "manual"),
                            "name": name,
                            "audio_url": audio_url,
                            "metadata_url": metadata_url,
                            "logo_file": logo_file,
                            "source": "manual",
                        })
                        self.changed()
                        self.send_json({"ok": True, "message": "Sender manuell hinzugefügt."})
                    elif parsed.path == "/api/startup":
                        self.get_store(writable=True).set_startup_station(form.get("id", [""])[0])
                        self.changed()
                        self.send_json({"ok": True, "message": "Startsender gespeichert."})
                    elif parsed.path == "/api/delete":
                        self.get_store(writable=True).delete_station(form.get("id", [""])[0])
                        self.changed()
                        self.send_json({"ok": True, "message": "Sender gelöscht."})
                    elif parsed.path == "/api/move":
                        self.get_store(writable=True).move_station(form.get("id", [""])[0], form.get("direction", [""])[0])
                        self.changed()
                        self.send_json({"ok": True, "message": "Reihenfolge gespeichert."})
                    elif parsed.path in ("/api/slideshow", "/api/slideshow/step", "/api/slideshow/albums"):
                        self.slideshow_set(parsed.path, form)
                    elif parsed.path == "/api/web-auth/toggle":
                        self.api_auth_toggle(form)
                    elif parsed.path == "/api/web-auth/password":
                        self.api_auth_password(form)
                    elif parsed.path == "/api/web-auth/users/add":
                        self.api_user_add(form)
                    elif parsed.path == "/api/web-auth/users/toggle":
                        self.api_user_toggle(form)
                    elif parsed.path == "/api/web-auth/users/album":
                        self.api_user_album(form)
                    elif parsed.path == "/api/web-auth/users/delete":
                        self.api_user_delete(form)
                    else:
                        self.send_error(404)
                except RadioBrowserUnavailable:
                    self.send_json({"ok": False, "error": SEARCH_ERROR}, status=503)
                except ValueError as error:
                    self.send_json({"ok": False, "error": str(error)}, status=400)
                except Exception as error:
                    LOGGER.exception("Webradio administration request failed: %r", error)
                    self.send_json({"ok": False, "error": ACTION_ERROR}, status=500)

            # --- Diashow auf dem Fernseher ---

            def slideshow_get(self, path):
                if user_page or owner.slideshow is None:
                    self.send_error(404)
                elif self.require_local_auth_admin():
                    if path == "/tv":
                        self.send_html(SLIDESHOW_PAGE)
                    elif path == "/api/slideshow/albums":
                        self.slideshow_albums()
                    else:
                        self.send_json({"ok": True, **owner.slideshow.state()})

            def slideshow_albums(self):
                try:
                    selected = set(owner.slideshow.albums())
                    albums = [
                        {"id": album["id"], "name": str(album.get("albumName") or "").strip() or "Ohne Namen",
                         "count": album.get("assetCount", 0)}
                        for album in self.immich_albums() if album.get("assetCount")
                    ]
                except (OSError, ValueError, KeyError) as error:
                    LOGGER.warning("Immich-Alben nicht abrufbar: %s", error)
                    self.send_json({"ok": False, "error": "Alben nicht erreichbar."}, status=503)
                    return
                if not any(album["id"] in selected for album in albums):
                    selected = {album["id"] for album in albums if album["name"] == "WEB Radio"}
                for album in albums:
                    album["selected"] = album["id"] in selected
                albums.sort(key=lambda album: (not album["selected"], album["name"].casefold()))
                self.send_json({"ok": True, "albums": albums,
                                "chronological": owner.slideshow.chronological()})

            def slideshow_set(self, path, form):
                if owner.slideshow is None:
                    self.send_error(404)
                elif not self.require_local_auth_admin():
                    return
                elif path == "/api/slideshow/step":
                    value = form.get("direction", [""])[0]
                    if value not in ("-1", "1"):
                        raise ValueError("Ungültige Richtung.")
                    owner.slideshow.step(int(value))
                    self.send_json({"ok": True})
                elif path == "/api/slideshow/albums":
                    albums = form.get("album", [])
                    if not albums or not all(ALBUM_ID.fullmatch(album) for album in albums):
                        raise ValueError("Ungültige Albumauswahl.")
                    order = form.get("order", ["random"])[0]
                    if order not in ("time", "random"):
                        raise ValueError("Ungültige Reihenfolge.")
                    owner.slideshow.select_albums(albums, order == "time")
                    self.send_json({"ok": True})
                else:
                    value = form.get("on", [""])[0]
                    if value not in ("0", "1"):
                        raise ValueError("Ungültiger Schalterwert.")
                    owner.slideshow.switch(value == "1")
                    self.send_json({"ok": True})

            # --- auth endpoints ---

            def api_login_status(self):
                """Return login status. Overridable by main server for auth + CSRF."""
                self.send_json({"ok": True, "authenticated": True})

            def require_local_auth_admin(self):
                try:
                    address = ipaddress.ip_address(self.client_address[0])
                except ValueError:
                    self.send_json({"ok": False, "error": "Ungültige Client-Adresse."}, status=403)
                    return False
                if not (address.is_private or address.is_loopback):
                    self.send_json({"ok": False, "error": "Diese Einstellung ist nur im lokalen Netz verfügbar."}, status=403)
                    return False
                return True

            def api_auth_status(self):
                if not self.require_local_auth_admin():
                    return
                config = owner.auth_config.load()
                default_password = web_auth.verify_password(
                    "gast", config.get("password_salt", ""), config.get("password_hash", "")
                )
                self.send_json({
                    "ok": True,
                    "guest_enabled": bool(config.get("guest_enabled", True)),
                    "default_password": default_password,
                    "users": [
                        {"username": username, "enabled": bool(entry.get("enabled", True)),
                                                 "immich_album": str(entry.get("immich_album") or "WEB Radio")}
                        for username, entry in sorted(
                            config.get("users", {}).items(), key=lambda item: item[0].casefold()
                        )
                    ],
                })

            def immich_albums(self):
                config_path = owner.base_dir / "immich_config.json"
                config = json.loads(config_path.read_text(encoding="utf-8"))
                base_url = str(config.get("immich_url", "")).strip().rstrip("/")
                api_key = str(config.get("api_key", "")).strip()
                if not base_url or not api_key:
                    raise ValueError("Immich-Konfiguration fehlt.")
                request = urllib.request.Request(
                    base_url + "/api/albums",
                    headers={"x-api-key": api_key, "Accept": "application/json"},
                )
                with urllib.request.urlopen(request, timeout=15) as response:
                    return json.loads(response.read())

            def api_auth_albums(self):
                if not self.require_local_auth_admin():
                    return
                try:
                    documents = self.immich_albums()
                    albums = sorted(
                        (str(album.get("albumName", "")).strip() for album in documents),
                        key=str.casefold,
                    )
                    self.send_json({"ok": True, "albums": [name for name in albums if name]})
                except (OSError, ValueError, json.JSONDecodeError) as error:
                    self.send_json({"ok": False, "error": str(error)}, status=503)

            def api_auth_toggle(self, form):
                if not self.require_local_auth_admin():
                    return
                raw = form.get("enabled", [""])[0].lower()
                if raw not in ("true", "false"):
                    raise ValueError("Ungültiger Aktivierungsstatus.")
                enabled = raw == "true"
                owner.auth_config.toggle_guest(enabled)
                self.send_json({"ok": True, "message": "Gastzugang aktiviert." if enabled else "Gastzugang deaktiviert."})

            def api_auth_password(self, form):
                if not self.require_local_auth_admin():
                    return
                password = form.get("password", [""])[0]
                confirmation = form.get("confirmation", [""])[0]
                if len(password) < 4:
                    raise ValueError("Das neue Passwort muss mindestens vier Zeichen lang sein.")
                if password != confirmation:
                    raise ValueError("Die Passwörter stimmen nicht überein.")
                owner.auth_config.change_password(password)
                self.send_json({"ok": True, "message": "Gastpasswort geändert."})

            def api_user_add(self, form):
                if not self.require_local_auth_admin():
                    return
                username = form.get("username", [""])[0].strip()
                password = form.get("password", [""])[0]
                config = owner.auth_config.load()
                if username.casefold() == str(config.get("guest_username", "GAST")).casefold():
                    raise ValueError("Dieser Benutzername ist für den Gastzugang reserviert.")
                if len(password) < 4:
                    raise ValueError("Das Passwort muss mindestens vier Zeichen lang sein.")
                if any(name.casefold() == username.casefold() for name in config.get("users", {})):
                    raise ValueError("Dieser Benutzer existiert bereits.")
                album_name = form.get("album", [""])[0].strip()
                if not album_name:
                    raise ValueError("Bitte ein Immich-Album auswählen.")
                owner.auth_config.add_user(username, password)
                owner.auth_config.set_user_album(username, album_name)
                self.send_json({"ok": True, "message": "Benutzer angelegt."})

            def api_user_toggle(self, form):
                if not self.require_local_auth_admin():
                    return
                username = form.get("username", [""])[0]
                raw = form.get("enabled", [""])[0].lower()
                if raw not in ("true", "false"):
                    raise ValueError("Ungültiger Aktivierungsstatus.")
                if not owner.auth_config.toggle_user(username, raw == "true"):
                    raise ValueError("Benutzer wurde nicht gefunden.")
                self.send_json({"ok": True, "message": "Benutzer aktualisiert."})

            def api_user_album(self, form):
                if not self.require_local_auth_admin():
                    return
                album_name = form.get("album", [""])[0].strip()
                if not album_name:
                    raise ValueError("Bitte ein Immich-Album auswählen.")
                if not owner.auth_config.set_user_album(
                    form.get("username", [""])[0], album_name
                ):
                    raise ValueError("Benutzer wurde nicht gefunden.")
                self.send_json({"ok": True, "message": "Immich-Album gespeichert."})

            def api_user_delete(self, form):
                if not self.require_local_auth_admin():
                    return
                if not owner.auth_config.remove_user(form.get("username", [""])[0]):
                    raise ValueError("Benutzer wurde nicht gefunden.")
                self.send_json({"ok": True, "message": "Benutzer gelöscht."})

            # --- search / stations ---

            def api_search(self, query):
                try:
                    results = search_logical_stations(query)
                    if not user_page:
                        self.resolve_missing_logos(results)
                    self.send_json({"ok": True, "results": results})
                except RadioBrowserUnavailable:
                    self.send_json({"ok": False, "error": SEARCH_ERROR}, status=503)
                except Exception as error:
                    LOGGER.exception("Radio search failed unexpectedly: %r", error)
                    self.send_json({"ok": False, "error": SEARCH_ERROR}, status=503)

            def resolve_missing_logos(self, results):
                store = self.get_store(writable=True)
                existing = {
                    normalize_station_name(station["name"]): station
                    for station in store.list_stations()
                    if not station.get("logo_file")
                }
                changed = False
                for result in results:
                    station = existing.get(result["key"])
                    if station is None:
                        continue
                    try:
                        logo_file = select_and_cache_logo(
                            station["name"], [], owner.logo_dir, owner.base_dir
                        )
                        if logo_file and store.update_logo(station["id"], logo_file):
                            changed = True
                    except Exception as error:
                        LOGGER.warning("Existing station logo resolution failed: %r", error)
                if changed:
                    self.changed()

            def station_payload(self):
                payload = []
                for station in self.get_store().list_stations():
                    logo_url, logo_file = "", station.get("logo_file", "")
                    if logo_file:
                        try:
                            version = (owner.base_dir / logo_file).resolve().stat().st_mtime_ns
                            logo_url = "/assets/{}?v={}".format(urllib.parse.quote(logo_file, safe="/"), version)
                        except OSError: pass
                    payload.append({"id": station["id"], "name": station["name"],
                                    "key": normalize_station_name(station["name"]), "logo_url": logo_url,
                                    "startup": bool(station.get("startup"))})
                return payload

            # --- utilities ---

            def read_form(self):
                try: length = min(int(self.headers.get("Content-Length", "0")), 16384)
                except ValueError: length = 0
                return urllib.parse.parse_qs(self.rfile.read(length).decode("utf-8", errors="replace"))

            def serve_asset(self, relative_name):
                try:
                    requested = (owner.base_dir / relative_name).resolve()
                    requested.relative_to(owner.logo_dir.resolve())
                    if not requested.is_file(): raise FileNotFoundError
                    data = requested.read_bytes()
                except (OSError, ValueError): self.send_error(404); return
                self.send_response(200)
                self.send_header("Content-Type", mimetypes.guess_type(str(requested))[0] or "application/octet-stream")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "public, max-age=86400")
                self.end_headers(); self.wfile.write(data)

            def send_html(self, data):
                self.send_response(200); self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(data))); self.send_header("Cache-Control", "no-store")
                self.end_headers(); self.wfile.write(data)

            def send_json(self, document, status=200):
                data = json.dumps(document, ensure_ascii=False).encode("utf-8")
                self.send_response(status); self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(data))); self.send_header("Cache-Control", "no-store")
                self.end_headers(); self.wfile.write(data)

            def log_message(self, format, *args):
                pass

        return Handler
