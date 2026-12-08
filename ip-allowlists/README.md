# Filtres d'IP partagés (`ip-allowlists`)

Les listes d'adresses autorisées sur les accès d'administration et de
supervision sont définies **une fois par cluster**, ici, et pas dans chaque
composant.

| Liste | Middleware | Pour qui |
| --- | --- | --- |
| `admin` | `admin-allowlist` | Les humains qui administrent : console et API d'admin de Keycloak, interface d'Argo CD… |
| `monitoring` | `monitoring-allowlist` | La supervision externe (Zabbix, `monitoring.dyingstar-game.com`) et la maison : `/health` de Keycloak… |

| Cluster | Values | Application Argo CD |
| --- | --- | --- |
| Maison (preprod, dev-shared) | [`values-preprod.yaml`](values-preprod.yaml) | [`argocd/preprod/infra/ip-allowlists-app.yaml`](../argocd/preprod/infra/ip-allowlists-app.yaml) (`develop`) |
| Prod | [`values-prod.yaml`](values-prod.yaml) | [`argocd/prod/infra/ip-allowlists-app.yaml`](../argocd/prod/infra/ip-allowlists-app.yaml) (`main`) |

Les adresses diffèrent d'un cluster à l'autre parce que Traefik ne voit pas
les clients de la même façon. À la maison, tout le LAN arrive par la réflexion
NAT d'OPNsense (192.168.20.1). En prod, Traefik est en réseau hôte et voit
l'IP publique de la maison. Le détail est en tête de chaque fichier de values.

## Pourquoi un Middleware par namespace

Une route Gateway API (`HTTPRoute`) ne peut référencer un Middleware Traefik
(filtre `ExtensionRef`) que **dans son propre namespace**. Le chart génère donc
le même Middleware dans chaque namespace listé sous `namespaces:`, à partir de
la même liste.

## Protéger une route

1. Si le namespace de la route n'est pas encore sous `namespaces:` dans
   `values-<env>.yaml`, l'ajouter avec les listes voulues, par exemple
   `mon-namespace: [admin]`.
2. Dans la route, ajouter le filtre :

   ```yaml
   filters:
     - type: ExtensionRef
       extensionRef:
         group: traefik.io
         kind: Middleware
         name: admin-allowlist
   ```

3. Merger l'ajout du namespace **avant** la route qui l'utilise : une route qui
   référence un Middleware absent n'est plus servie par Traefik.

Ne jamais recopier une liste d'IP dans un composant.

## Changer une adresse

Une seule ligne par cluster : `lists.<nom>` dans `values-<env>.yaml`. C'est le
cas, par exemple, si l'IP publique de la maison change (elle est dynamique) ou
si le serveur Zabbix change d'adresse.

Ne jamais passer à une stratégie `ipStrategy` qui lit `X-Forwarded-For` : le
client pourrait forger cet en-tête.

## Vérifier

```bash
helm template ip-allowlists ip-allowlists -f ip-allowlists/values-preprod.yaml
helm template ip-allowlists ip-allowlists -f ip-allowlists/values-prod.yaml
```

Une liste demandée sous `namespaces:` qui n'existe pas dans `lists:` fait
échouer le rendu.
