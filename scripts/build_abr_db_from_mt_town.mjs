// -*- coding: utf-8 -*-
/**
 * Build @digital-go-jp/abr-geocoder common.sqlite and 54+ Trie cache (.abrg2) files
 * offline strictly from D:\dev\Giin\data\private\mt_town_all.csv.zip (SSoT).
 */

import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const GIIN_ROOT = path.resolve(__dirname, '..');

function parseArgs(argv) {
  const opts = {
    zipPath: path.join(GIIN_ROOT, 'data', 'private', 'mt_town_all.csv.zip'),
    abrgDir: path.join(GIIN_ROOT, 'data', 'private', 'abr_geocoder'),
    threads: Math.max(1, Math.min(8, os.cpus().length || 4)),
  };
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    if (a === '--zip' && argv[i + 1]) {
      opts.zipPath = path.resolve(argv[++i]);
    } else if (a === '--abrg-dir' && argv[i + 1]) {
      opts.abrgDir = path.resolve(argv[++i]);
    } else if (a === '--threads' && argv[i + 1]) {
      opts.threads = Math.max(1, parseInt(argv[++i], 10) || opts.threads);
    } else if (a === '-h' || a === '--help') {
      console.log('Usage: node build_abr_db_from_mt_town.mjs [--zip <mt_town_all.csv.zip>] [--abrg-dir <dir>] [--threads <n>]');
      process.exit(0);
    }
  }
  return opts;
}

function resolveAbrgModules(abrgDir) {
  const appPkgDir = path.join(abrgDir, 'runtime', 'app', 'node_modules');
  const abrgPkgRoot = path.join(appPkgDir, '@digital-go-jp', 'abr-geocoder');
  if (!fs.existsSync(abrgPkgRoot)) {
    throw new Error(`@digital-go-jp/abr-geocoder runtime not found at: ${abrgPkgRoot}`);
  }
  const appRequire = createRequire(path.join(abrgDir, 'runtime', 'app', 'package.json'));
  const unzipper = appRequire('unzipper');
  const csvParser = appRequire('csv-parser');
  const { DownloadDbController } = appRequire(path.join(abrgPkgRoot, 'build', 'drivers', 'database', 'download-db-controller.js'));
  const { toPrefLgCode } = appRequire(path.join(abrgPkgRoot, 'build', 'domain', 'types', 'pref-lg-code.js'));
  const crc32LibMod = appRequire(path.join(abrgPkgRoot, 'build', 'domain', 'services', 'crc32-lib.js'));
  const CRC32Lib = crc32LibMod.default || crc32LibMod;
  const { AbrGeocoderDiContainer } = appRequire(path.join(abrgPkgRoot, 'build', 'usecases', 'geocode', 'models', 'abr-geocoder-di-container.js'));
  const { createGeocodeCaches } = appRequire(path.join(abrgPkgRoot, 'build', 'usecases', 'geocode', 'services', 'create-geocode-caches.js'));
  return {
    unzipper,
    csvParser,
    DownloadDbController,
    toPrefLgCode,
    CRC32Lib,
    AbrGeocoderDiContainer,
    createGeocodeCaches,
  };
}

function cleanDirFiles(dirPath, predicate) {
  if (!fs.existsSync(dirPath)) {
    fs.mkdirSync(dirPath, { recursive: true });
    return;
  }
  for (const name of fs.readdirSync(dirPath)) {
    if (predicate(name)) {
      fs.rmSync(path.join(dirPath, name), { recursive: true, force: true });
    }
  }
}

async function main() {
  const opts = parseArgs(process.argv.slice(2));
  if (!fs.existsSync(opts.zipPath)) {
    console.error(`[ERROR] Required Digital Agency ABR master ZIP not found: ${opts.zipPath}`);
    process.exit(1);
  }
  const zipStat = fs.statSync(opts.zipPath);
  if (zipStat.size <= 0) {
    console.error(`[ERROR] ABR master ZIP is empty: ${opts.zipPath}`);
    process.exit(1);
  }

  const {
    unzipper,
    csvParser,
    DownloadDbController,
    toPrefLgCode,
    CRC32Lib,
    AbrGeocoderDiContainer,
    createGeocodeCaches,
  } = resolveAbrgModules(opts.abrgDir);

  const dataDir = path.join(opts.abrgDir, 'database');
  const cacheDir = path.join(opts.abrgDir, 'cache');

  // Rebuild cleanly to prevent stale artifacts
  cleanDirFiles(dataDir, (name) => name === 'common.sqlite' || name.startsWith('common.sqlite-') || name === 'source_manifest.json');
  cleanDirFiles(cacheDir, (name) => name.endsWith('.abrg2') || name.endsWith('.tmp'));

  console.log(`[ABR-BUILD] Reading ${opts.zipPath} (${zipStat.size.toLocaleString()} bytes)...`);
  const t0 = Date.now();

  const prefMap = new Map();
  const cityByPrefMap = new Map();
  const townRows = [];
  const townPosRows = [];
  let totalRead = 0;
  let skippedAbolished = 0;

  const zipStream = fs.createReadStream(opts.zipPath).pipe(unzipper.Parse({ forceStream: true }));
  let foundCsv = false;
  for await (const entry of zipStream) {
    if (entry.type === 'File' && entry.path.toLowerCase().endsWith('.csv')) {
      foundCsv = true;
      await new Promise((resolve, reject) => {
        const parser = csvParser({
          mapHeaders: ({ header }) => header.replace(/^\uFEFF/, '').trim(),
        });
        entry
          .pipe(parser)
          .on('data', (row) => {
            totalRead += 1;
            const abltDate = (row.ablt_date || '').trim();
            if (abltDate) {
              skippedAbolished += 1;
              return;
            }
            const lgCode = (row.lg_code || '').trim();
            const machiazaId = (row.machiaza_id || '').trim();
            const pref = (row.pref || '').trim();
            if (!lgCode || !machiazaId || !pref) {
              return;
            }
            const prefPrefix = lgCode.slice(0, 2);
            const prefLgCode = toPrefLgCode(lgCode) || `${prefPrefix}0001`;
            if (!prefMap.has(prefPrefix)) {
              const pObj = { lg_code: prefLgCode, pref };
              pObj.crc32 = CRC32Lib.fromRecord(pObj);
              prefMap.set(prefPrefix, pObj);
            }
            if (!cityByPrefMap.has(prefPrefix)) {
              cityByPrefMap.set(prefPrefix, new Map());
            }
            const prefCities = cityByPrefMap.get(prefPrefix);
            if (!prefCities.has(lgCode)) {
              const cObj = {
                lg_code: lgCode,
                county: (row.county || '').trim(),
                city: (row.city || '').trim(),
                ward: (row.ward || '').trim(),
              };
              cObj.crc32 = CRC32Lib.fromRecord(cObj);
              prefCities.set(lgCode, cObj);
            }
            const tObj = {
              lg_code: lgCode,
              machiaza_id: machiazaId,
              oaza_cho: (row.oaza_cho || '').trim(),
              chome: (row.chome || '').trim(),
              koaza: (row.koaza || '').trim(),
              rsdt_addr_flg: (row.rsdt_addr_flg || '0').trim(),
              koaza_aka_code: (row.koaza_aka_code || '0').trim(),
            };
            tObj.crc32 = CRC32Lib.fromRecord(tObj);
            townRows.push(tObj);
            townPosRows.push({
              lg_code: lgCode,
              machiaza_id: machiazaId,
              rep_lat: '0',
              rep_lon: '0',
            });
          })
          .on('end', resolve)
          .on('error', reject);
      });
    } else {
      entry.autodrain();
    }
  }

  if (!foundCsv) {
    throw new Error(`No CSV file found inside ${opts.zipPath}`);
  }
  if (prefMap.size !== 47) {
    throw new Error(`Expected 47 prefectures in ${opts.zipPath}, got ${prefMap.size}`);
  }
  if (townRows.length === 0) {
    throw new Error(`Zero active town rows parsed from ${opts.zipPath}`);
  }

  const prefRows = Array.from(prefMap.values());
  const prefPosRows = prefRows.map((p) => ({
    lg_code: p.lg_code,
    rep_lat: '0',
    rep_lon: '0',
  }));

  let totalCities = 0;
  for (const m of cityByPrefMap.values()) {
    totalCities += m.size;
  }
  console.log(
    `[ABR-BUILD] Parsed csv_rows=${totalRead} (skipped_abolished=${skippedAbolished}) -> prefs=${prefRows.length}, cities=${totalCities}, towns=${townRows.length}`
  );

  const downloadCtrl = new DownloadDbController({
    type: 'sqlite3',
    dataDir,
  });
  const commonDb = await downloadCtrl.openCommonDb();
  try {
    await commonDb.prefCsvRows(prefRows);
    await commonDb.prefPosCsvRows(prefPosRows);

    // IMPORTANT: CommonDbDownloadSqlite3.cityCsvRows reads rows[0].lg_code for prefKey per batch!
    for (const prefCities of cityByPrefMap.values()) {
      const cRows = Array.from(prefCities.values());
      const cPosRows = cRows.map((c) => ({
        lg_code: c.lg_code,
        rep_lat: '0',
        rep_lon: '0',
      }));
      await commonDb.cityCsvRows(cRows);
      await commonDb.cityPosCsvRows(cPosRows);
    }

    const CHUNK = 20000;
    for (let i = 0; i < townRows.length; i += CHUNK) {
      await commonDb.townCsvRows(townRows.slice(i, i + CHUNK));
      await commonDb.townPosCsvRows(townPosRows.slice(i, i + CHUNK));
    }
  } finally {
    await commonDb.close();
  }

  console.log(`[ABR-BUILD] Building Trie caches into ${cacheDir} (threads=${opts.threads})...`);
  const container = new AbrGeocoderDiContainer({
    database: {
      type: 'sqlite3',
      dataDir,
    },
    cacheDir,
    debug: false,
  });
  await createGeocodeCaches({
    container,
    maxConcurrency: opts.threads,
  });

  const cacheFiles = fs.readdirSync(cacheDir).filter((f) => f.endsWith('.abrg2'));
  if (cacheFiles.length < 54) {
    throw new Error(`Expected at least 54 .abrg2 cache files, got ${cacheFiles.length}`);
  }

  const manifest = {
    source_zip: opts.zipPath,
    zip_size: zipStat.size,
    zip_mtime_ms: zipStat.mtimeMs,
    csv_total_rows: totalRead,
    skipped_abolished: skippedAbolished,
    pref_count: prefRows.length,
    city_count: totalCities,
    town_count: townRows.length,
    cache_files: cacheFiles.length,
    built_at: new Date().toISOString(),
  };
  const manifestPath = path.join(dataDir, 'source_manifest.json');
  const tmpManifest = `${manifestPath}.tmp`;
  fs.writeFileSync(tmpManifest, JSON.stringify(manifest, null, 2), 'utf-8');
  fs.renameSync(tmpManifest, manifestPath);

  const elapsed = ((Date.now() - t0) / 1000).toFixed(2);
  console.log(`[ABR-BUILD] Completed in ${elapsed}s: prefs=${manifest.pref_count}, cities=${manifest.city_count}, towns=${manifest.town_count}, caches=${manifest.cache_files}`);
}

main().catch((err) => {
  console.error('[ERROR] ABR offline DB build failed:', err);
  process.exit(1);
});
