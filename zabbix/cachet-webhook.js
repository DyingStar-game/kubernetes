// Zabbix media type « Cachet » (webhook) : met à jour le statut d'un composant
// de la page de statut Cachet 3 (status.dyingstar-game.com).
//
// Il est déclenché par l'action « Cachet status page » sur chaque événement de
// trigger qui porte le tag `cachet_component=<id>` (tag de l'hôte, ou tag du
// trigger dont la valeur est une macro {$CACHET_*} de l'hôte) : problème,
// résolution ou mise à jour (fermeture manuelle, changement de sévérité).
// Un tag vide (macro {$CACHET_*} non renseignée sur l'hôte) est ignoré.
//
// Le statut n'est PAS déduit de l'événement reçu. Le webhook relit à chaque fois
// les problèmes encore ouverts qui portent ce tag, avec l'API Zabbix et le jeton
// en lecture seule de `cachet-bot`, puis prend le pire. Résultat :
//   - une aggravation (Average puis High) fait passer le composant en Major
//     outage ;
//   - la résolution d'un problème ne remet pas le composant en Operational tant
//     qu'un autre problème reste ouvert.
// Voir zabbix/README.md.
//
// Paramètres (définis par zabbix/apply-status.py, jamais dans le dépôt
// pour les jetons) :
//   cachet_url     https://status.dyingstar-game.com
//   cachet_token   jeton d'API Cachet, capacité components.manage
//   zabbix_url     https://monitoring.dyingstar-game.com/api_jsonrpc.php
//   zabbix_token   jeton d'API de cachet-bot (lecture du groupe DyingStar)
//   component_id   {EVENT.TAGS.cachet_component}
//
// Statuts Cachet 3 (ComponentStatusEnum) : 1 Operational, 2 Performance issues,
// 3 Partial outage, 4 Major outage.

function jsonRequest(method, url, headers, body) {
    var request = new HttpRequest();
    request.addHeader('Content-Type: application/json');
    request.addHeader('Accept: application/json');
    headers.forEach(function (h) { request.addHeader(h); });
    var response = method === 'PUT'
        ? request.put(url, JSON.stringify(body))
        : request.post(url, JSON.stringify(body));
    var code = request.getStatus();
    if (code < 200 || code >= 300) {
        throw method + ' ' + url + ' returned HTTP ' + code + ': ' + response;
    }
    return JSON.parse(response);
}

// Pire sévérité (0..5) des problèmes ouverts du composant, -1 s'il n'y en a pas.
function worstOpenSeverity(params) {
    var out = jsonRequest('POST', params.zabbix_url, ['Authorization: Bearer ' + params.zabbix_token], {
        jsonrpc: '2.0',
        method: 'problem.get',
        params: {
            output: ['eventid', 'severity'],
            source: 0,
            object: 0,
            tags: [{tag: 'cachet_component', value: params.component_id, operator: 1}]
        },
        id: 1
    });
    if (out.error) {
        throw 'Zabbix problem.get: ' + JSON.stringify(out.error);
    }
    var worst = -1;
    out.result.forEach(function (p) {
        worst = Math.max(worst, parseInt(p.severity, 10));
    });
    return worst;
}

function cachetStatus(severity) {
    if (severity < 0) {
        return 1;     // aucun problème ouvert
    }
    if (severity >= 4) {
        return 4;     // High, Disaster
    }
    if (severity === 3) {
        return 3;     // Average
    }
    return 2;         // Warning, Information, Not classified
}

try {
    var params = JSON.parse(value);
    // Hôte lié à un template de jeu sans macro {$CACHET_*} : pas de composant Cachet.
    if (typeof params.component_id === 'string' && params.component_id.trim() === '') {
        Zabbix.log(4, '[Cachet webhook] empty component_id, skipped');
        return 'skipped: no Cachet component';
    }
    ['cachet_url', 'cachet_token', 'zabbix_url', 'zabbix_token', 'component_id'].forEach(function (key) {
        if (typeof params[key] !== 'string' || params[key].trim() === '' || params[key].indexOf('{') === 0) {
            throw 'Missing or unresolved parameter "' + key + '"';
        }
    });
    if (!/^\d+$/.test(params.component_id)) {
        throw 'component_id must be numeric, got "' + params.component_id + '"';
    }

    var severity = worstOpenSeverity(params);
    var status = cachetStatus(severity);
    var endpoint = params.cachet_url.replace(/\/+$/, '') + '/api/components/' + params.component_id;
    jsonRequest('PUT', endpoint, ['Authorization: Bearer ' + params.cachet_token], {status: status});

    var result = 'component ' + params.component_id + ': worst open severity ' + severity + ' -> status ' + status;
    Zabbix.log(4, '[Cachet webhook] ' + result);
    return result;
}
catch (error) {
    Zabbix.log(3, '[Cachet webhook] failed: ' + error);
    throw 'Cachet webhook failed: ' + error;
}
