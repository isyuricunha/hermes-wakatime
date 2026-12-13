// Official composable Semantic Release engine, without the npm publisher.
import semanticRelease, { getLogger, resolveConfig, resolveEnvCi } from '@semantic-release/core';

const cwd = process.cwd();
const env = process.env;
const envCi = resolveEnvCi({ cwd, env });
const stdout = process.stdout;
const stderr = process.stderr;
const logger = getLogger({ stdout, stderr });
const dryRun = process.argv.includes('--dry-run');
if (!dryRun && (!envCi.isCi || envCi.isPr || envCi.branch !== 'main')) {
  throw new Error('Publication requires CI on main; use --dry-run for local checks.');
}
const context = { cwd, env, envCi, logger, stdout, stderr };
const { options, plugins } = await resolveConfig(context, { dryRun }, { buildPlugins: true });
await semanticRelease({ context: { ...context, options }, plugins });
