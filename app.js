/* KIEMTECH PMU IA — application (comptes, historique, statistiques, pronostic) */
(function () {
  "use strict";

  var CFG = window.KIEMTECH || {};
  var API = (CFG.supabaseUrl || "").replace(/\/$/, "");
  var KEY = CFG.supabaseKey || "";
  var STORE = "kiemtech.session.v1";

  var state = {
    session: null,   // { access_token, refresh_token, expires_at }
    user: null,      // { id, email, created_at, user_metadata }
    races: null,
    providers: null,
    error: ""
  };

  /* ---------------------------------------------------------------- utils */
  function el(id) { return document.getElementById(id); }
  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }
  function fr(n, d) {
    var v = Number(n);
    if (!isFinite(v)) return "—";
    return v.toFixed(d == null ? 1 : d).replace(".", ",");
  }
  function titleCase(s) {
    return String(s || "").toLowerCase().replace(/(^|[\s\-'])([a-zà-ÿ])/g, function (m, a, b) {
      return a + b.toUpperCase();
    });
  }
  function hipName(s) {
    return titleCase(String(s || "").replace(/^HIPPODROME (DE |D')/, ""));
  }

  /* ----------------------------------------------------------------- auth */
  function headers(extra) {
    var h = { apikey: KEY, "Content-Type": "application/json" };
    if (state.session && state.session.access_token) {
      h.Authorization = "Bearer " + state.session.access_token;
    }
    return Object.assign(h, extra || {});
  }

  function saveSession(s) {
    state.session = s;
    try {
      if (s) localStorage.setItem(STORE, JSON.stringify(s));
      else localStorage.removeItem(STORE);
    } catch (e) { /* stockage indisponible */ }
  }

  function loadSession() {
    try {
      var raw = localStorage.getItem(STORE);
      if (!raw) return null;
      var s = JSON.parse(raw);
      if (!s || !s.access_token) return null;
      return s;
    } catch (e) { return null; }
  }

  function authError(json, fallback) {
    if (!json) return fallback;
    return json.msg || json.error_description || json.message || json.error || fallback;
  }

  function signup(email, password) {
    return fetch(API + "/auth/v1/signup", {
      method: "POST", headers: headers(),
      body: JSON.stringify({ email: email, password: password })
    }).then(function (r) {
      return r.json().then(function (j) { return { ok: r.ok, status: r.status, j: j }; });
    });
  }

  function login(email, password) {
    return fetch(API + "/auth/v1/token?grant_type=password", {
      method: "POST", headers: headers(),
      body: JSON.stringify({ email: email, password: password })
    }).then(function (r) {
      return r.json().then(function (j) { return { ok: r.ok, status: r.status, j: j }; });
    });
  }

  function refresh() {
    if (!state.session || !state.session.refresh_token) return Promise.resolve(false);
    return fetch(API + "/auth/v1/token?grant_type=refresh_token", {
      method: "POST", headers: headers(),
      body: JSON.stringify({ refresh_token: state.session.refresh_token })
    }).then(function (r) {
      if (!r.ok) return false;
      return r.json().then(function (j) {
        saveSession({
          access_token: j.access_token,
          refresh_token: j.refresh_token,
          expires_at: j.expires_at
        });
        return true;
      });
    }).catch(function () { return false; });
  }

  function fetchUser() {
    if (!state.session) return Promise.resolve(null);
    return fetch(API + "/auth/v1/user", { headers: headers() }).then(function (r) {
      if (r.status === 401) return null;
      return r.json();
    });
  }

  function saveData(data) {
    return fetch(API + "/auth/v1/user", {
      method: "PUT", headers: headers(),
      body: JSON.stringify({ data: data })
    }).then(function (r) { return r.json().then(function (j) { return { ok: r.ok, j: j }; }); });
  }

  function logout() {
    var s = state.session;
    saveSession(null);
    state.user = null;
    if (s && s.access_token) {
      fetch(API + "/auth/v1/logout", { method: "POST", headers: headers() }).catch(function () {});
    }
  }

  function fetchSettings() {
    return fetch(API + "/auth/v1/settings", { headers: { apikey: KEY } })
      .then(function (r) { return r.json(); })
      .then(function (j) { state.providers = (j && j.external) || {}; return state.providers; })
      .catch(function () { state.providers = {}; return state.providers; });
  }

  function returnUrl() {
    return location.origin + location.pathname;
  }

  function googleSignIn() {
    if (!state.providers || !state.providers.google) {
      msg("La connexion Google n'est pas encore activée côté Supabase : elle le sera dès que le fournisseur sera configuré.", true);
      return;
    }
    var url = API + "/auth/v1/authorize?provider=google&flow_type=implicit&redirect_to=" +
      encodeURIComponent(returnUrl());
    location.href = url;
  }

  /* Session renvoyée par Google dans l'URL (#access_token=...). */
  function sessionFromHash() {
    var raw = (location.hash || "").replace(/^#/, "");
    if (!raw) return null;
    var p = new URLSearchParams(raw);
    if (p.get("error_description") || p.get("error")) {
      msg(String(p.get("error_description") || p.get("error")).replace(/\+/g, " "), true);
    }
    var at = p.get("access_token");
    if (!at) return null;
    var s = {
      access_token: at,
      refresh_token: p.get("refresh_token") || "",
      expires_at: Number(p.get("expires_at")) || Math.floor(Date.now() / 1000) + 3600
    };
    try { history.replaceState(null, "", returnUrl()); } catch (e) { /* ignore */ }
    return s;
  }

  /* ---------------------------------------------------------------- picks */
  function picks() {
    var meta = (state.user && state.user.user_metadata) || {};
    var k = meta.kiemtech || {};
    return Array.isArray(k.picks) ? k.picks : [];
  }

  function persistPicks(list) {
    if (!state.user) return Promise.resolve(false);
    var data = Object.assign({}, state.user.user_metadata || {}, { kiemtech: { picks: list } });
    return saveData({ kiemtech: { picks: list } }).then(function (res) {
      if (res.ok) state.user.user_metadata = data;
      return res.ok;
    });
  }

  function addPick(race) {
    if (!state.user) return Promise.resolve(false);
    var list = picks().slice();
    var id = String(Date.now()) + "-" + Math.floor(Math.random() * 1000);
    list.unshift({
      id: id,
      date: race.date,
      course: race.numero,
      nom: race.course.nom,
      hippodrome: hipName(race.reunion.hippodrome),
      arrivee: race.arrivee,
      cg: (race.couples_gagnants[0] || {}).combinaison || [],
      trio: (race.trios[0] || {}).combinaison || [],
      statut: "attente",
      cree: new Date().toISOString()
    });
    return persistPicks(list.slice(0, 300));
  }

  function setStatut(id, statut) {
    var list = picks().map(function (p) {
      if (p.id === id) p.statut = statut;
      return p;
    });
    return persistPicks(list);
  }

  function removePick(id) {
    return persistPicks(picks().filter(function (p) { return p.id !== id; }));
  }

  /* ----------------------------------------------------------------- data */
  function loadRaces() {
    return fetch(CFG.dataUrl || "races.json", { cache: "no-store" })
      .then(function (r) {
        if (!r.ok) throw new Error("données indisponibles");
        return r.json();
      })
      .then(function (j) { state.races = j; return j; })
      .catch(function () { state.races = null; return null; });
  }

  /* ----------------------------------------------------------------- vues */
  var TITLES = {
    home: ["Accueil", "Arrivée probable, cotes et combinaisons des courses du jour"],
    courses: ["Courses du jour", "Toutes les courses, l'arrivée probable et les combinaisons"],
    ia: ["Pronostic IA", "La sélection du modèle pour le Quinté+ du jour"],
    history: ["Historique", "Vos pronostics suivis et leurs résultats"],
    stats: ["Statistiques", "Votre réussite, calculée sur vos pronostics"]
  };

  function show(view) {
    ["home", "courses", "ia", "history", "stats"].forEach(function (v) {
      var sec = el("view-" + v);
      if (sec) sec.classList.toggle("on", v === view);
    });
    Array.prototype.forEach.call(document.querySelectorAll("#tabs button"), function (b) {
      b.classList.toggle("on", b.getAttribute("data-view") === view);
    });
    var t = TITLES[view] || TITLES.home;
    el("pageTitle").textContent = t[0];
    el("pageSub").textContent = t[1];
    window.scrollTo(0, 0);
    if (view === "history") renderHistory();
    if (view === "stats") renderStats();
  }

  function renderAuth() {
    var guest = el("authGuest"), userBox = el("authUser");
    if (!guest || !userBox) return;
    var logged = !!state.user;
    guest.classList.toggle("hide", logged);
    userBox.classList.toggle("hide", !logged);
    if (logged) {
      el("userEmail").textContent = state.user.email || "";
      var since = state.user.created_at ? new Date(state.user.created_at) : null;
      el("userSince").textContent = since
        ? "Compte créé le " + since.toLocaleDateString("fr-FR") + " · " + picks().length + " pronostic(s) suivi(s)"
        : "";
    }
  }

  function msg(text, isError) {
    var m = el("authMsg");
    if (!m) return;
    m.textContent = text || "";
    m.className = "msg" + (isError ? " err" : "");
  }

  /* --------------------------------------------------------------- courses */
  function courseCard(race) {
    var c = race.course, r = race.reunion;
    var hip = hipName(r.hippodrome);
    var hh = (c.heure_utc || "00:00").split(":");
    var hp = String((parseInt(hh[0], 10) + 1) % 24).padStart(2, "0") + ":" + hh[1];
    var tops = race.chevaux.slice(0, 3).map(function (h) {
      return '<div class="top3"><span class="tn">' + h.num + "</span><b>" + esc(h.nom) +
        "</b><small>" + esc(h.driver) + "</small><em>" + fr(h.p_victoire * 100) + " %</em></div>";
    }).join("");
    function chips(list) {
      return (list || []).map(function (it) {
        return '<span class="chip">' + it.combinaison.join("-") + "<em>" + fr(it.p * 100) + " %</em></span>";
      }).join("");
    }
    var rows = race.chevaux.map(function (h) {
      return "<tr><td class=n>" + h.num + "</td><td><b>" + esc(h.nom) + "</b><small>" + esc(h.driver) +
        "</small></td><td class=c>" + fr(h.cote) + '</td><td class=p>' + fr(h.p_victoire * 100) +
        '%<i style="width:' + (h.p_victoire * 100).toFixed(1) + '%"></i></td><td class=p>' +
        fr(h.p_top5 * 100) + '%<i style="width:' + (h.p_top5 * 100).toFixed(1) + '%"></i></td></tr>';
    }).join("");
    return '<div class="card race" id="race-' + race.numero + '">' +
      "<h3>" + race.numero + " · " + esc(c.nom) + (race.quinte ? ' <span class="bq">Quinté+</span>' : "") + "</h3>" +
      '<p class="meta">' + esc(hip) + " · " + hp + " heure de Paris (" + c.heure_utc + " GMT) · " +
      c.distance + " m · " + c.partants + " partants</p>" +
      '<div class="arr"><span class="lab">Arrivée probable</span><span class="val">' +
      race.arrivee.join(" - ") + "</span></div>" +
      '<div class="tops">' + tops + "</div>" +
      '<div class="jeux">' +
      '<div class="jl"><span class="jl-t">Couplé gagnant</span><span class="chips">' + chips(race.couples_gagnants) + "</span></div>" +
      '<div class="jl"><span class="jl-t">Couplé placé</span><span class="chips">' + chips(race.couples_places) + "</span></div>" +
      '<div class="jl"><span class="jl-t">Trio</span><span class="chips">' + chips(race.trios) + "</span></div>" +
      "</div>" +
      '<details><summary>Tous les partants et leurs chances</summary><table><thead><tr>' +
      "<th>N°</th><th>Cheval / driver</th><th>Cote</th><th>Victoire</th><th>Top 5</th></tr></thead><tbody>" +
      rows + "</tbody></table></details>" +
      '<div class="racefoot"><p class="fine">Ordre exact ' + fr(race.p_arrivee_exacte * 100, 2) +
      " % · les 3 favoris sur le podium " + fr(race.p_podium_ensemble * 100) + " %</p>" +
      '<button class="btn small" data-pick="' + race.numero + '">Suivre ce pronostic</button></div>' +
      "</div>";
  }

  function renderCourses() {
    var list = el("coursesList"), meta = el("coursesMeta");
    if (!list) return;
    if (!state.races) {
      meta.textContent = "Les données du jour ne sont pas disponibles pour le moment.";
      list.innerHTML = "";
      return;
    }
    var d = new Date(state.races.date + "T12:00:00");
    meta.textContent = state.races.courses.length + " courses analysées · " +
      d.toLocaleDateString("fr-FR", { weekday: "long", day: "numeric", month: "long", year: "numeric" });
    list.innerHTML = state.races.courses.map(courseCard).join("");
    Array.prototype.forEach.call(list.querySelectorAll("[data-pick]"), function (btn) {
      btn.addEventListener("click", function () {
        var num = btn.getAttribute("data-pick");
        var race = state.races.courses.filter(function (x) { return x.numero === num; })[0];
        if (!race) return;
        if (!state.user) {
          show("home");
          msg("Créez un compte pour suivre un pronostic.", true);
          return;
        }
        btn.disabled = true;
        btn.textContent = "Enregistrement…";
        addPick(race).then(function (ok) {
          btn.textContent = ok ? "Suivi ✓" : "Réessayer";
          btn.disabled = !ok;
          renderAuth(); renderHomeStats();
        });
      });
    });
  }

  function renderIA() {
    var box = el("iaBox");
    if (!box) return;
    if (!state.races) { box.innerHTML = '<p class="muted">Données indisponibles.</p>'; return; }
    var quinte = state.races.courses.filter(function (x) { return x.quinte; })[0] || state.races.courses[0];
    if (!quinte) { box.innerHTML = '<p class="muted">Aucune course aujourd\'hui.</p>'; return; }
    var top = quinte.chevaux.slice(0, 5).map(function (h, i) {
      return "<tr><td class=n>" + h.num + "</td><td><b>" + esc(h.nom) + "</b><small>" + esc(h.driver) +
        "</small></td><td class=c>" + fr(h.cote) + "</td><td class=p>" + fr(h.p_victoire * 100) + " %</td></tr>";
    }).join("");
    function chips(list) {
      return (list || []).map(function (it) {
        return '<span class="chip">' + it.combinaison.join("-") + "<em>" + fr(it.p * 100) + " %</em></span>";
      }).join("");
    }
    box.innerHTML =
      "<h3>" + esc(quinte.course.nom) + ' <span class="bq">Quinté+</span></h3>' +
      '<p class="meta">' + quinte.numero + " · " + esc(quinte.course.distance) + " m · " +
      quinte.course.partants + " partants</p>" +
      '<div class="arr"><span class="lab">Sélection du modèle</span><span class="val">' +
      quinte.arrivee.join(" - ") + "</span></div>" +
      '<table><thead><tr><th>N°</th><th>Cheval</th><th>Cote</th><th>Victoire</th></tr></thead><tbody>' +
      top + "</tbody></table>" +
      '<div class="jeux" style="margin-top:10px">' +
      '<div class="jl"><span class="jl-t">Couplé gagnant</span><span class="chips">' + chips(quinte.couples_gagnants) + "</span></div>" +
      '<div class="jl"><span class="jl-t">Couplé placé</span><span class="chips">' + chips(quinte.couples_places) + "</span></div>" +
      '<div class="jl"><span class="jl-t">Trio</span><span class="chips">' + chips(quinte.trios) + "</span></div>" +
      "</div>" +
      '<div class="racefoot"><p class="fine">Probabilités tirées des cotes du marché (marge retirée), modèle de Harville.</p>' +
      '<button class="btn small" data-pick="' + quinte.numero + '">Suivre ce pronostic</button></div>';

    var btn = box.querySelector("[data-pick]");
    if (btn) btn.addEventListener("click", function () {
      if (!state.user) { show("home"); msg("Créez un compte pour suivre un pronostic.", true); return; }
      btn.disabled = true;
      addPick(quinte).then(function (ok) {
        btn.textContent = ok ? "Suivi ✓" : "Réessayer";
        btn.disabled = !ok;
        renderAuth(); renderHomeStats();
      });
    });
  }

  function renderHistory() {
    var box = el("historyList"), empty = el("historyEmpty");
    if (!box) return;
    if (!state.user) {
      box.innerHTML = '<p class="muted">Connectez-vous pour voir vos pronostics.</p>';
      empty.classList.add("hide");
      return;
    }
    var list = picks();
    empty.classList.toggle("hide", list.length > 0);
    box.innerHTML = list.map(function (p) {
      var cls = p.statut === "gagne" ? "tag gagne" : p.statut === "perdu" ? "tag perdu" : "tag";
      var lab = p.statut === "gagne" ? "Gagné" : p.statut === "perdu" ? "Perdu" : "En attente";
      var d = new Date(p.date + "T12:00:00");
      return '<div class="hist"><div class="h-top"><div><div class="h-t">' + esc(p.course) + " · " + esc(p.nom) + "</div>" +
        '<div class="h-m">' + d.toLocaleDateString("fr-FR") + " · " + esc(p.hippodrome) + " · arrivée " +
        (p.arrivee || []).join("-") + "</div></div><span class=\"" + cls + "\">" + lab + "</span></div>" +
        '<div class="h-m">Couplé ' + (p.cg || []).join("-") + " · Trio " + (p.trio || []).join("-") + "</div>" +
        '<div class="row"><button class="pill" data-st="' + p.id + '|gagne">Marquer gagné</button>' +
        '<button class="pill" data-st="' + p.id + '|perdu">Marquer perdu</button>' +
        '<button class="pill" data-st="' + p.id + '|attente">En attente</button>' +
        '<button class="pill" data-st="' + p.id + '|suppr">Supprimer</button></div></div>';
    }).join("");
    Array.prototype.forEach.call(box.querySelectorAll("[data-st]"), function (b) {
      b.addEventListener("click", function () {
        var parts = b.getAttribute("data-st").split("|");
        var id = parts[0], act = parts[1];
        b.disabled = true;
        var p = act === "suppr" ? removePick(id) : setStatut(id, act);
        p.then(function () { renderHistory(); renderAuth(); });
      });
    });
  }

  function renderStats() {
    var grid = el("statsGrid"), note = el("statsNote");
    if (!grid) return;
    var list = picks();
    var gagne = list.filter(function (p) { return p.statut === "gagne"; }).length;
    var perdu = list.filter(function (p) { return p.statut === "perdu"; }).length;
    var attente = list.filter(function (p) { return p.statut === "attente"; }).length;
    var juge = gagne + perdu;
    var taux = juge ? Math.round((gagne / juge) * 100) : null;
    var parDate = {};
    list.forEach(function (p) { parDate[p.date] = true; });
    function tile(v, lab) { return '<div class="g"><b>' + v + "</b><span>" + lab + "</span></div>"; }
    grid.innerHTML =
      tile(list.length, "pronostics suivis") +
      tile(gagne, "gagnants") +
      tile(perdu, "perdus") +
      tile(taux == null ? "—" : taux + " %", "taux de réussite");
    note.textContent = attente + " en attente · " + Object.keys(parDate).length + " jour(s) d'activité" +
      (state.user ? "" : " · connectez-vous pour voir vos chiffres");
  }

  function renderHomeStats() {
    var box = el("homeStats");
    if (!box) return;
    var list = picks();
    var gagne = list.filter(function (p) { return p.statut === "gagne"; }).length;
    var juge = gagne + list.filter(function (p) { return p.statut === "perdu"; }).length;
    var taux = juge ? Math.round((gagne / juge) * 100) + " %" : "—";
    var n = state.races ? state.races.courses.length : "—";
    box.innerHTML =
      "<div><b>" + n + "</b>courses du jour</div>" +
      "<div><b>" + list.length + "</b>pronostics suivis</div>" +
      "<div><b>" + taux + "</b>réussite</div>";
  }

  /* ------------------------------------------------------------------ boot */
  function afterLogin() {
    return fetchUser().then(function (u) {
      state.user = u && u.id ? u : null;
      renderAuth();
      renderHomeStats();
      renderCourses();
      renderIA();
      renderHistory();
      renderStats();
    });
  }

  function bind() {
    Array.prototype.forEach.call(document.querySelectorAll("#tabs button"), function (b) {
      b.addEventListener("click", function () { show(b.getAttribute("data-view")); });
    });

    el("toLogin").addEventListener("click", function () {
      el("formLogin").classList.remove("hide");
      el("formSignup").classList.add("hide");
    });

    el("formSignup").addEventListener("submit", function (e) {
      e.preventDefault();
      msg("Création du compte…");
      signup(el("suEmail").value.trim(), el("suPass").value).then(function (res) {
        if (!res.ok) {
          if (res.status === 429) {
            msg("Trop de demandes d'inscription en ce moment (limite d'envoi d'e-mails). Réessayez dans une heure.", true);
          } else {
            msg(authError(res.j, "Impossible de créer le compte."), true);
          }
          return;
        }
        if (res.j && res.j.access_token) {
          saveSession({ access_token: res.j.access_token, refresh_token: res.j.refresh_token, expires_at: res.j.expires_at });
          msg("Compte créé, vous êtes connecté.");
          afterLogin();
        } else {
          msg("Compte créé. Ouvrez le lien reçu par e-mail pour l'activer, puis connectez-vous.");
          el("formLogin").classList.remove("hide");
          el("formSignup").classList.add("hide");
        }
      }).catch(function () { msg("Connexion impossible, réessayez.", true); });
    });

    el("formLogin").addEventListener("submit", function (e) {
      e.preventDefault();
      msg("Connexion…");
      login(el("liEmail").value.trim(), el("liPass").value).then(function (res) {
        if (!res.ok) { msg(authError(res.j, "E-mail ou mot de passe incorrect."), true); return; }
        saveSession({ access_token: res.j.access_token, refresh_token: res.j.refresh_token, expires_at: res.j.expires_at });
        msg("Bienvenue !");
        afterLogin();
      }).catch(function () { msg("Connexion impossible, réessayez.", true); });
    });

    if (el("btnGoogle")) el("btnGoogle").addEventListener("click", googleSignIn);

    el("btnLogout").addEventListener("click", function () {
      logout();
      msg("Vous êtes déconnecté.");
      renderAuth(); renderHomeStats(); renderHistory(); renderStats();
    });
  }

  function boot() {
    bind();
    var fromHash = sessionFromHash();
    if (fromHash) saveSession(fromHash);
    var s = fromHash || loadSession();
    state.session = s || null;
    fetchSettings();
    loadRaces().then(function () {
      renderCourses(); renderIA(); renderHomeStats();
      if (!state.session) { renderAuth(); renderHistory(); renderStats(); return; }
      var expired = state.session.expires_at && state.session.expires_at * 1000 < Date.now() + 30000;
      var ready = expired ? refresh() : Promise.resolve(true);
      ready.then(function (ok) {
        if (!ok) { saveSession(null); state.session = null; renderAuth(); renderHistory(); renderStats(); return; }
        afterLogin();
      });
    });
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", boot);
  else boot();
})();
