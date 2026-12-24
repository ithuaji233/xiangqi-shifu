module.exports = {
  multipass: true,
  plugins: [
    {
      name: 'preset-default',
      params: {
        overrides: {
          removeViewBox: false,
          convertPathData: { floatPrecision: 0, transformPrecision: 1 },
          cleanupNumericValues: { floatPrecision: 0 },
          convertTransform: { floatPrecision: 0 },
        },
      },
    },
  ],
};

