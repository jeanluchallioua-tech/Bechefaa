"""Essai ponctuel, depuis la racine du projet sur la caisse de production."""
from copy import deepcopy
import json
from clean_caisse.deliveroo_production_menu_phase6 import MenuTransport, target, API_HOST

def main():
    dest = target()
    if (dest['brand_id'], dest['site_id']) != ('bechefaa-fr', 'bechefaa-fontenay-01') or API_HOST != 'https://api.developers.deliveroo.com':
        raise RuntimeError('Destination inattendue')
    transport = MenuTransport()
    token = transport.token()
    url = API_HOST + '/site/v1/brands/bechefaa-fr/sites/bechefaa-fontenay-01/opening_hours'
    def read():
        return transport.send(url, 'GET', token=token)['opening_hours']
    def write(hours):
        transport.send(url, 'POST', data=json.dumps({'opening_hours': hours}).encode(), token=token, json_response=False)
    before = read()
    trial = deepcopy(before)
    for day, key, old, new in [('friday','local_end_time','14:30','13:30'), ('saturday','local_start_time','19:30','18:45')]:
        if len(trial[day]) != 1 or trial[day][0][key] != old:
            raise RuntimeError('Planning modifié depuis le diagnostic')
        trial[day][0][key] = new
    if len(before) != 7:
        raise RuntimeError('Planning incomplet')
    print('Sauvegarde initiale:', json.dumps(before), flush=True)
    try:
        write(trial)
        if read() != trial:
            raise RuntimeError('Modification non confirmée')
        print('Modification confirmée', flush=True)
    finally:
        write(before)
        if read() != before:
            raise RuntimeError('RESTAURATION NON CONFIRMÉE')
        print('Planning initial restauré et relu', flush=True)

if __name__ == '__main__':
    main()
