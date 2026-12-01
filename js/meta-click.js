// ==========================================================================
// Sirius Official Site — meta-click.js
//
// 対象の曲ページで配信先ボタンが押されたとき、
//   1. Google アナリティクスへ streaming_service_click を送る(全訪問者)。
//   2. 条件をすべて満たす場合だけ、Meta Pixel(Sirius Pixel)へ StreamingServiceClick を1件送る。
//   3. 2 を送り、かつ中継先(capiEndpoint)が設定されているときは、同じイベントIDを
//      コンバージョンAPIの中継先にも送る(Meta側で1件にまとめられる)。
// privacy.html の「Metaへの送信を停止する」ボタンもこのファイルが担当する。
//
// Metaへの送信条件を1つでも満たさないときは、Metaのスクリプト読み込み・Cookieへのアクセス・
// Pixelと中継先への送信をいずれも行わない。リンクの動作には一切手を加えない。
// ==========================================================================

(function () {
  "use strict";

  var CONFIG = {
    // 送信機能の主電源。false の間は何も読み込まず、何も送らない。
    // true にするのは、privacy.html の未記入欄を埋め、運営者が有効化を承認した後だけ。
    enabled: true,

    pixelId: "899757066015431",
    eventName: "StreamingServiceClick",

    // 実送信を許可する公開ホスト。ローカル確認やプレビューでは送らない。
    liveHost: "sirius1264.github.io",

    // Meta広告のリンクに固定で付けているパラメータ。すべて一致したときだけ広告経由とみなす。
    adParams: { utm_source: "meta", utm_medium: "paid_social" },

    // 日本からの訪問とみなすブラウザのタイムゾーン(推定)。
    timeZone: "Asia/Tokyo",

    // 対象にする配信先。TuneCoreのリダイレクトURL /to/{service}/{release_id} の service 部分。
    services: ["apple_music", "spotify", "youtube_music_key", "line", "amazon_music_unlimited"],

    // 停止設定を保存する localStorage のキー("1" = 停止中)。
    optOutKey: "sirius_meta_optout",

    // コンバージョンAPI(サーバー経由の送信)の中継先URL。空文字の間は中継先へ何も送らない。
    // Metaのアクセストークンは中継先(Cloudflare Workers)側にだけ保存し、ここには書かない。
    capiEndpoint: "https://sirius-meta-capi.tapno.workers.dev/",

    // Google アナリティクスへ送る専用イベント名(Metaの条件とは無関係に、全訪問者が対象)。
    gaEventName: "streaming_service_click"
  };

  // --- 停止設定(同じブラウザの全タブで共有) -----------------------------------

  // true = 停止中 / false = 停止していない / null = 保存領域が使えず不明
  function readOptOut() {
    try {
      var storage = window.localStorage;
      var probe = CONFIG.optOutKey + "_probe";
      storage.setItem(probe, "1");
      storage.removeItem(probe);
      return storage.getItem(CONFIG.optOutKey) === "1";
    } catch (e) {
      return null;
    }
  }

  function writeOptOut(stopped) {
    try {
      if (stopped) window.localStorage.setItem(CONFIG.optOutKey, "1");
      else window.localStorage.removeItem(CONFIG.optOutKey);
      return true;
    } catch (e) {
      return false;
    }
  }

  // --- 送信してよいかの判定 ------------------------------------------------------

  // 曲ページのボタン群に、生成スクリプト(scripts/sync_tunecore.py)が付けた目印を読む。
  // 目印が無いページ(対象外の曲・トップ・一覧)では null。
  function findTarget() {
    var box = document.querySelector(".track-page-buttons[data-meta-song][data-meta-release]");
    if (!box) return null;
    var song = box.getAttribute("data-meta-song");
    var release = box.getAttribute("data-meta-release");
    if (!/^[A-Za-z0-9]+$/.test(song) || !/^[0-9]+$/.test(release)) return null;
    if (!new RegExp("/music/" + song + "\\.html$").test(window.location.pathname)) return null;
    return { box: box, song: song, release: release };
  }

  function cameFromAd() {
    var params;
    try {
      params = new URLSearchParams(window.location.search);
    } catch (e) {
      return false;
    }
    for (var key in CONFIG.adParams) {
      if (params.get(key) !== CONFIG.adParams[key]) return false;
    }
    return true;
  }

  function inTargetTimeZone() {
    try {
      return Intl.DateTimeFormat().resolvedOptions().timeZone === CONFIG.timeZone;
    } catch (e) {
      return false;
    }
  }

  function maySend(target) {
    return (
      CONFIG.enabled === true &&
      !!target &&
      window.location.hostname === CONFIG.liveHost &&
      cameFromAd() &&
      inTargetTimeZone() &&
      readOptOut() === false
    );
  }

  // 押されたリンクが対象の配信先ボタンなら service 名を返す。対象外なら null。
  function serviceOf(link, target) {
    var href = link.getAttribute("href");
    for (var i = 0; i < CONFIG.services.length; i++) {
      var service = CONFIG.services[i];
      if (href === "https://www.tunecore.co.jp/to/" + service + "/" + target.release) return service;
    }
    return null;
  }

  // --- Meta Pixel ---------------------------------------------------------------

  // Meta標準の読み込みコードと同じ動き。PageView は送らない。
  // autoConfig を切り、ボタン文言やページ情報の自動収集(自動イベント設定)を行わせない。
  function loadPixel() {
    if (window.fbq) return;
    var fbq = (window.fbq = function () {
      if (fbq.callMethod) fbq.callMethod.apply(fbq, arguments);
      else fbq.queue.push(arguments);
    });
    if (!window._fbq) window._fbq = fbq;
    fbq.push = fbq;
    fbq.loaded = true;
    fbq.version = "2.0";
    fbq.queue = [];

    var script = document.createElement("script");
    script.async = true;
    script.src = "https://connect.facebook.net/en_US/fbevents.js";
    document.head.appendChild(script);

    fbq("set", "autoConfig", false, CONFIG.pixelId);
    fbq("init", CONFIG.pixelId);
  }

  // Metaのスクリプト本体が実際に読み込めたか。広告ブロックなどで読み込めなかった場合は false。
  function pixelLoaded() {
    return !!(window.fbq && window.fbq.callMethod);
  }

  // --- イベントID・Cookie --------------------------------------------------------

  // 1回のクリックに1つ。Pixelと中継先に同じ値を渡し、Meta側で重複を1件にまとめさせる。
  function newEventId() {
    try {
      if (window.crypto && typeof window.crypto.randomUUID === "function") return window.crypto.randomUUID();
    } catch (e) {}
    var part = function () {
      return Math.random().toString(36).slice(2, 12);
    };
    return Date.now().toString(36) + "-" + part() + part();
  }

  function readCookie(name) {
    try {
      var found = document.cookie.match(new RegExp("(?:^|; )" + name + "=([^;]*)"));
      return found ? decodeURIComponent(found[1]) : "";
    } catch (e) {
      return "";
    }
  }

  // --- Google アナリティクス ------------------------------------------------------

  function sendGa(target, service) {
    try {
      if (typeof window.gtag !== "function") return;
      window.gtag("event", CONFIG.gaEventName, { song_id: target.song, service: service });
    } catch (e) {}
  }

  // --- コンバージョンAPI(中継先への送信) ----------------------------------------

  // 呼び出し側で maySend() を確認済みのときだけ呼ぶ。
  // Pixel本体が読み込めていないブラウザ(広告ブロックなど)からは送らない。
  // 送信の成否は待たず、リンクの移動を妨げない。
  function sendCapi(target, service, eventId) {
    if (!CONFIG.capiEndpoint) return;
    if (!pixelLoaded()) return;
    var body;
    try {
      body = JSON.stringify({
        event_name: CONFIG.eventName,
        event_id: eventId,
        event_time: Math.floor(Date.now() / 1000),
        event_source_url: window.location.href.split("#")[0],
        song_id: target.song,
        service: service,
        fbp: readCookie("_fbp"),
        fbc: readCookie("_fbc")
      });
    } catch (e) {
      return;
    }
    try {
      if (window.navigator && typeof window.navigator.sendBeacon === "function") {
        if (window.navigator.sendBeacon(CONFIG.capiEndpoint, body)) return;
      }
    } catch (e) {}
    try {
      if (typeof window.fetch === "function") {
        window
          .fetch(CONFIG.capiEndpoint, { method: "POST", body: body, keepalive: true, mode: "no-cors", credentials: "omit" })
          .catch(function () {});
      }
    } catch (e) {}
  }

  function initTrackPage() {
    var target = findTarget();
    if (!target) return;

    // 送信機能が有効なときだけ、ページ上の告知文を表示する。
    var notice = document.getElementById("metaNotice");
    if (notice && CONFIG.enabled === true) notice.hidden = false;

    if (maySend(target)) loadPixel();

    target.box.addEventListener("click", function (event) {
      var link = event.target && event.target.closest ? event.target.closest("a") : null;
      if (!link) return;
      var service = serviceOf(link, target);
      if (!service) return;
      sendGa(target, service);
      // 別タブで停止された場合に備えて、押された時点でもう一度判定する。
      if (!maySend(target)) return;
      loadPixel();
      var eventId = newEventId();
      window.fbq(
        "trackSingleCustom",
        CONFIG.pixelId,
        CONFIG.eventName,
        { song_id: target.song, service: service },
        { eventID: eventId }
      );
      sendCapi(target, service, eventId);
    });
  }

  // --- privacy.html: 現在の状態表示と停止ボタン ---------------------------------

  function initPrivacyPage() {
    var states = document.querySelectorAll("[data-meta-when]");
    for (var i = 0; i < states.length; i++) {
      var wanted = states[i].getAttribute("data-meta-when") === "on";
      states[i].hidden = wanted !== (CONFIG.enabled === true);
    }

    // サーバー経由の送信(コンバージョンAPI)の説明は、中継先が設定されているときだけ表示する。
    var capiNotes = document.querySelectorAll("[data-meta-capi]");
    for (var j = 0; j < capiNotes.length; j++) {
      capiNotes[j].hidden = !(CONFIG.enabled === true && !!CONFIG.capiEndpoint);
    }

    var button = document.getElementById("metaOptToggle");
    var status = document.getElementById("metaOptStatus");
    if (!button || !status) return;

    function render() {
      var stopped = readOptOut();
      if (stopped === null) {
        status.textContent =
          "このブラウザでは設定を保存できません。そのため、このブラウザからMetaへの送信は行われません。";
        button.hidden = true;
        return;
      }
      button.hidden = false;
      status.textContent = stopped
        ? "現在の設定：このブラウザからMetaへの送信を停止しています。"
        : "現在の設定：停止していません。";
      button.textContent = stopped ? "停止を解除する" : "このブラウザでMetaへの送信を停止する";
      button.setAttribute("aria-pressed", stopped ? "true" : "false");
    }

    button.addEventListener("click", function () {
      var next = readOptOut() !== true;
      if (!writeOptOut(next)) {
        status.textContent = "設定を保存できませんでした。このブラウザからMetaへの送信は行われません。";
        return;
      }
      render();
    });

    // 別のタブで設定が変わったら表示を合わせる。
    window.addEventListener("storage", function (event) {
      if (event.key === null || event.key === CONFIG.optOutKey) render();
    });

    render();
  }

  function start() {
    initTrackPage();
    initPrivacyPage();
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
  else start();
})();
