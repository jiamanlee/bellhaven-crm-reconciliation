import re
import time
from urllib.parse import urljoin
import requests
from bs4 import BeautifulSoup

def scrape():
    home_url = 'https://analyst-assessment-production.up.railway.app/'
    home_response = requests.get(home_url, timeout=20)
    home_response.raise_for_status()
    home_soup = BeautifulSoup(home_response.content, 'html.parser')
    directory_link = home_soup.select_one('a[href="/communities"]')
    if directory_link is None:
        raise ValueError('Community directory link not found. Check the homepage HTML.')
    directory_url = urljoin(home_url, directory_link['href'])
    print('Directory:', directory_url)
    featured_urls = set()
    for link in home_soup.select('a[href^="/communities/"]'):
        featured_urls.add(urljoin(home_url, link['href']))
    print('Unique location links on the homepage:', len(featured_urls))
    directory_urls = set()
    visited_pages = set()
    page_url = directory_url
    while page_url:
        if page_url in visited_pages:
            raise ValueError('Repeated directory page. Check the Next link.')
        visited_pages.add(page_url)
        response = requests.get(page_url, timeout=20)
        response.raise_for_status()
        soup = BeautifulSoup(response.content, 'html.parser')
        if len(visited_pages) == 1:
            count = re.search('(\\d+)\\s+communities listed', soup.get_text(' ', strip=True))
            if not count:
                raise ValueError('Could not verify the directory total.')
            expected_count = int(count.group(1))
        links = soup.select('a[href^="/communities/"]')
        for link in links:
            directory_urls.add(urljoin(page_url, link['href']))
        print(f'Page {len(visited_pages)}: {len(links)} links | {len(directory_urls)} unique so far')
        next_link = soup.find('a', href=True, string=re.compile('^\\s*Next\\b'))
        page_url = urljoin(page_url, next_link['href']) if next_link else None
    if len(directory_urls) != expected_count:
        raise ValueError(f'Expected {expected_count} directory links, found {len(directory_urls)}.')
    location_urls = sorted(directory_urls | featured_urls)
    print('Homepage only:', len(featured_urls - directory_urls))
    print('Total unique location URLs:', len(location_urls))

    def scrape_location(url):
        response = requests.get(url, timeout=20)
        response.raise_for_status()
        page = BeautifulSoup(response.content, 'html.parser')
        details = {}
        for label in page.select('dt'):
            key = label.get_text(strip=True)
            details[key] = label.find_next_sibling('dd')
        street, city_line = details['Address'].stripped_strings
        city, state_zip = city_line.rsplit(',', 1)
        state, zip_code = state_zip.split()
        care_offerings = list(details['Care Offerings'].stripped_strings)
        if not care_offerings:
            raise ValueError(f'No care offerings found at {url}')
        return {'name': page.select_one('h1').get_text(strip=True), 'street': street, 'city': city.strip(), 'state': state, 'zip': zip_code, 'care_offerings': care_offerings, 'phone': details['Phone'].get_text(strip=True) if details.get('Phone') else None, 'source_url': url}
    website_rows = []
    required = ['name', 'street', 'city', 'state', 'zip', 'care_offerings']
    home_count = re.search('serve\\s+(\\d+)\\s+communities', home_soup.get_text(' ', strip=True))
    if not home_count or len(set(location_urls)) != int(home_count.group(1)):
        raise ValueError('Homepage location count does not match discovered URLs.')
    for i, url in enumerate(location_urls, start=1):
        try:
            row = scrape_location(url)
            missing = [field for field in required if not row.get(field)]
            if missing:
                raise ValueError(f'Missing fields: {missing}')
        except (requests.RequestException, KeyError, ValueError, AttributeError, TypeError) as error:
            raise RuntimeError(f'Stopped at {i}/{len(location_urls)}: {url}') from error
        website_rows.append(row)
        if i % 5 == 0 or i == len(location_urls):
            print(f'Collected {i}/{len(location_urls)} locations')
        time.sleep(0.2)
    collected_urls = [row['source_url'] for row in website_rows]
    if len(collected_urls) != len(set(collected_urls)) or set(collected_urls) != set(location_urls):
        raise ValueError('Missing or duplicate source URLs. Stop before matching.')
    return website_rows

class CRM:

    def __init__(self, token):
        if not token.strip():
            raise ValueError('Missing token')
        self.headers = {'Authorization': 'Bearer ' + token.strip()}

    def call(self, method, path='', **kwargs):
        r = requests.request(method, 'https://analyst-assessment-production.up.railway.app/api/v1/accounts' + path, headers=self.headers, timeout=25, allow_redirects=False, **kwargs)
        if not 200 <= r.status_code < 300:
            raise RuntimeError(f'{method} failed (HTTP {r.status_code}). Check the CRM before retrying.')
        return r.json() if r.content else {}

    def accounts(self):
        rows = []
        page = 1
        total = None
        while True:
            result = self.call('GET', params={'page': page, 'page_size': 50})
            if total is None:
                total = result['total']
            batch = result['data']
            if result['page'] != page or total != result['total'] or (not batch):
                raise ValueError('Inconsistent pagination')
            rows.extend(batch)
            if len(rows) >= total:
                if len(rows) != total or len({r['account_id'] for r in rows}) != total:
                    raise ValueError('Invalid account count')
                return rows
            page += 1

    def patch(self, aid, values):
        self.call('PATCH', '/' + aid, json=values)

    def create(self, values):
        self.call('POST', json=values)
