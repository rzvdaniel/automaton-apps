(function (root) {
  "use strict";
  var SHAPES = [
    ["CA", "Canada", "M60,55 L110,48 L175,45 L220,58 L235,88 L210,115 L155,112 L100,112 L72,92 Z"],
    ["US", "United States", "M78,112 L155,112 L212,115 L222,132 L202,158 L170,162 L145,172 L120,158 L84,152 Z M42,60 L72,62 L72,84 L48,82 Z"],
    ["MX", "Mexico", "M95,155 L125,158 L142,174 L148,196 L132,198 L112,182 Z"],
    ["BR", "Brazil", "M205,222 L248,225 L278,248 L272,286 L246,312 L222,296 L210,262 Z"],
    ["AR", "Argentina", "M206,302 L236,308 L224,368 L208,372 L200,336 Z"],
    ["CO", "Colombia", "M178,214 L204,216 L204,242 L182,240 Z"],
    ["CL", "Chile", "M192,294 L204,296 L202,368 L192,362 Z"],
    ["PE", "Peru", "M176,242 L202,248 L202,288 L182,282 Z"],
    ["VE", "Venezuela", "M196,204 L224,208 L220,224 L198,222 Z"],
    ["GL", "Greenland", "M248,24 L315,20 L330,48 L296,82 L262,74 Z"],
    ["IS", "Iceland", "M336,68 L356,66 L358,78 L338,80 Z"],
    ["GB", "United Kingdom", "M368,94 L382,92 L386,116 L370,118 Z"],
    ["IE", "Ireland", "M356,102 L367,102 L366,115 L355,114 Z"],
    ["PT", "Portugal", "M360,136 L369,136 L368,154 L359,154 Z"],
    ["ES", "Spain", "M369,134 L394,134 L392,156 L369,156 Z"],
    ["FR", "France", "M376,114 L402,114 L404,136 L378,136 Z"],
    ["BE", "Belgium", "M394,108 L404,108 L404,115 L394,115 Z"],
    ["NL", "Netherlands", "M396,100 L406,100 L406,108 L396,108 Z"],
    ["DE", "Germany", "M404,98 L424,98 L424,122 L404,122 Z"],
    ["CH", "Switzerland", "M404,122 L416,122 L416,130 L404,130 Z"],
    ["IT", "Italy", "M408,130 L424,130 L434,156 L422,160 L412,142 Z"],
    ["AT", "Austria", "M418,120 L434,120 L434,129 L418,129 Z"],
    ["PL", "Poland", "M424,96 L448,96 L448,116 L424,116 Z"],
    ["CZ", "Czechia", "M422,114 L438,114 L438,122 L422,122 Z"],
    ["DK", "Denmark", "M408,86 L419,86 L419,96 L408,96 Z"],
    ["NO", "Norway", "M404,54 L424,48 L422,84 L404,84 Z"],
    ["SE", "Sweden", "M422,52 L440,56 L438,90 L422,88 Z"],
    ["FI", "Finland", "M440,52 L458,56 L456,86 L440,86 Z"],
    ["UA", "Ukraine", "M448,108 L492,108 L494,130 L450,130 Z"],
    ["RO", "Romania", "M444,126 L466,126 L466,140 L444,140 Z"],
    ["BG", "Bulgaria", "M446,140 L466,140 L466,150 L446,150 Z"],
    ["GR", "Greece", "M442,150 L458,150 L456,166 L442,164 Z"],
    ["TR", "Turkey", "M464,144 L516,144 L516,164 L464,164 Z"],
    ["RU", "Russia", "M460,46 L600,40 L740,50 L772,76 L724,110 L620,118 L522,118 L462,104 Z"],
    ["MA", "Morocco", "M360,164 L388,164 L384,186 L356,184 Z"],
    ["DZ", "Algeria", "M386,164 L422,166 L422,202 L382,200 Z"],
    ["EG", "Egypt", "M456,174 L486,174 L486,204 L456,204 Z"],
    ["NG", "Nigeria", "M404,224 L428,224 L428,246 L404,246 Z"],
    ["KE", "Kenya", "M478,242 L498,242 L498,268 L478,268 Z"],
    ["ZA", "South Africa", "M434,310 L476,310 L468,348 L438,346 Z"],
    ["SA", "Saudi Arabia", "M490,180 L534,184 L538,218 L502,218 Z"],
    ["AE", "United Arab Emirates", "M534,196 L548,196 L548,208 L534,208 Z"],
    ["IR", "Iran", "M518,154 L560,158 L558,190 L520,186 Z"],
    ["IL", "Israel", "M482,172 L490,172 L490,186 L482,186 Z"],
    ["KZ", "Kazakhstan", "M524,106 L596,106 L594,136 L524,136 Z"],
    ["PK", "Pakistan", "M560,162 L584,164 L580,196 L558,192 Z"],
    ["IN", "India", "M582,168 L624,174 L616,232 L594,234 L580,198 Z"],
    ["BD", "Bangladesh", "M624,188 L636,188 L636,204 L624,204 Z"],
    ["CN", "China", "M596,120 L692,118 L704,158 L674,192 L620,186 L594,156 Z"],
    ["HK", "Hong Kong", "M676,192 L686,192 L686,200 L676,200 Z"],
    ["TW", "Taiwan", "M698,186 L706,186 L706,200 L698,200 Z"],
    ["KR", "South Korea", "M704,142 L716,142 L716,158 L704,158 Z"],
    ["JP", "Japan", "M724,126 L744,128 L740,164 L722,162 Z"],
    ["VN", "Vietnam", "M662,196 L676,198 L678,232 L666,230 Z"],
    ["TH", "Thailand", "M646,202 L662,202 L662,232 L646,228 Z"],
    ["MY", "Malaysia", "M650,234 L672,234 L672,248 L650,248 Z"],
    ["SG", "Singapore", "M658,248 L668,248 L668,256 L658,256 Z"],
    ["ID", "Indonesia", "M642,256 L722,258 L720,276 L644,274 Z"],
    ["PH", "Philippines", "M696,204 L712,204 L712,234 L696,234 Z"],
    ["AU", "Australia", "M666,294 L754,294 L762,346 L724,364 L668,348 Z"],
    ["NZ", "New Zealand", "M774,352 L790,348 L786,378 L770,376 Z"]
  ];

  function heatLevel(count, max) {
    if (!count || !max) return 0;
    var ratio = count / max;
    if (ratio >= 0.65) return 4;
    if (ratio >= 0.35) return 3;
    if (ratio >= 0.15) return 2;
    return 1;
  }

  function render(origins, activeCode) {
    var counts = {};
    var max = 0;
    (origins || []).forEach(function (o) {
      counts[o.code] = o.count;
      if (o.count > max) max = o.count;
    });
    var paths = SHAPES.map(function (item) {
      var code = item[0], name = item[1], d = item[2];
      var count = counts[code] || 0;
      var level = heatLevel(count, max);
      var cls = "wm-country" + (level ? " wm-heat-" + level : "") + (activeCode === code ? " wm-active" : "");
      return '<path class="' + cls + '" data-code="' + code + '" data-name="' + name + '" data-count="' + count + '" d="' + d + '"/>';
    }).join("");
    return '<svg class="wm-svg" viewBox="20 15 790 380" role="img" aria-label="World map of attack origins">' + paths + "</svg>";
  }

  root.GateWorld = { render: render };
})(window);
