// The page needs plain JavaScript numbers for the server Decimal values.
import * as TYTX from '@genrojs/tytx';

TYTX.setDecimalLibrary('number');

export {TYTX};
export * from '@genrojs/bag';
export const version = GENRO_BAG_VERSION;
