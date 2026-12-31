// Executed in the CRM API image. Load the production migration configuration only.
const {DataSource} = require('typeorm')
const {databaseConfig} = require('./apps/api/dist/config/database.config')
async function probe() {
  const options = databaseConfig({get:key=>process.env[key]})
  const db = new DataSource({...options, synchronize:false, migrationsRun:false})
  await db.initialize()
  try {
    const counts = async () => JSON.stringify(await db.query(
      'SELECT (SELECT count(*) FROM organizations), (SELECT count(*) FROM masters) AS members, (SELECT count(*) FROM work_orders) AS orders'))
    const before = await counts()
    const applied = await db.runMigrations({transaction:'all'})
    if (!db.migrations.length || await db.showMigrations() || before !== await counts())
      throw Error('CRM migration validation failed')
    const rows = await db.query('SELECT name FROM migrations')
    const names = new Set(db.migrations.map(m=>m.name || m.constructor.name))
    if (rows.length !== names.size || rows.some(row=>!names.has(row.name))) throw Error('Unknown migration')
    process.stdout.write(JSON.stringify({version:require('./package.json').version, changes:applied.length}))
  } finally {
    await db.destroy()
  }
}
probe().catch(()=>process.exitCode=1)
