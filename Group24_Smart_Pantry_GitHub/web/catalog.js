'use strict';
(function (root) {
  const LIQUID_SIZES = [
    {id: 'mini_can', label: 'Mini Can', oz: 7.5, ml: 222},
    {id: 'glass', label: 'Glass / Cup', oz: 8, ml: 240},
    {id: 'sleek_can', label: 'Sleek Can', oz: 11.2, ml: 330},
    {id: 'us_can', label: 'US Can', oz: 12, ml: 355},
    {id: 'bottle', label: 'Bottle / Grande', oz: 16.9, ml: 500},
    {id: 'venti', label: 'Large / Venti', oz: 20, ml: 590},
  ];

  const DEFAULT_SOLID_SIZES = [
    {id: 'handful', label: 'Small Portion', g: 45},
    {id: 'regular', label: 'Regular', g: 120},
    {id: 'bowl', label: 'Bowl / Plate', g: 300},
  ];

  // Per 100 ml (for liquid) or per 100 g (for solid)
  const ITEMS = [
    // --- SODAS & DRINKS ---
    {
      id: 'coca_cola', category: 'sodas', unit_kind: 'liquid', icon: 'soda', name: 'Coca-Cola', defaultSize: 'us_can',
      variants: [
        {id: 'classic', label: 'Classic', per100: {calories: 42, sugar_g: 10.6, caffeine_mg: 9.6, protein_g: 0}},
        {id: 'zero', label: 'Zero Sugar', per100: {calories: 0, sugar_g: 0, caffeine_mg: 9.6, protein_g: 0}},
        {id: 'diet', label: 'Diet Coke', per100: {calories: 0, sugar_g: 0, caffeine_mg: 12.9, protein_g: 0}},
        {id: 'cherry', label: 'Cherry', per100: {calories: 43, sugar_g: 11.0, caffeine_mg: 9.6, protein_g: 0}},
      ],
    },
    {
      id: 'ginger_ale', category: 'sodas', unit_kind: 'liquid', icon: 'soda', name: 'Ginger Ale', defaultSize: 'us_can',
      variants: [
        {id: 'regular', label: 'Regular', per100: {calories: 38, sugar_g: 9.5, caffeine_mg: 0, protein_g: 0}},
        {id: 'diet', label: 'Diet / Zero', per100: {calories: 0, sugar_g: 0, caffeine_mg: 0, protein_g: 0}},
      ],
    },
    {
      id: 'sprite', category: 'sodas', unit_kind: 'liquid', icon: 'soda', name: 'Sprite', defaultSize: 'us_can',
      variants: [
        {id: 'regular', label: 'Regular', per100: {calories: 40, sugar_g: 10.0, caffeine_mg: 0, protein_g: 0}},
        {id: 'zero', label: 'Zero Sugar', per100: {calories: 0, sugar_g: 0, caffeine_mg: 0, protein_g: 0}},
      ],
    },
    {
      id: 'boba_tea', category: 'sodas', unit_kind: 'liquid', icon: 'boba', name: 'Milk Tea / Boba', defaultSize: 'bottle',
      variants: [
        {id: 'regular', label: 'Full Sugar', per100: {calories: 82, sugar_g: 11.5, caffeine_mg: 18, protein_g: 1.2}},
        {id: 'half', label: '50% Sugar', per100: {calories: 62, sugar_g: 6.2, caffeine_mg: 18, protein_g: 1.2}},
        {id: 'zero', label: 'Unsweetened', per100: {calories: 36, sugar_g: 1.5, caffeine_mg: 18, protein_g: 1.2}},
      ],
    },
    {
      id: 'sparkling_water', category: 'sodas', unit_kind: 'liquid', icon: 'water', name: 'Sparkling Water', defaultSize: 'us_can',
      variants: [
        {id: 'plain', label: 'Unsweetened', per100: {calories: 0, sugar_g: 0, caffeine_mg: 0, protein_g: 0}},
        {id: 'electrolyte', label: 'Electrolyte', per100: {calories: 4, sugar_g: 0, caffeine_mg: 0, protein_g: 0}},
      ],
    },
    {
      id: 'orange_juice', category: 'sodas', unit_kind: 'liquid', icon: 'juice', name: 'Orange Juice', defaultSize: 'glass',
      variants: [
        {id: 'pure', label: '100% Juice', per100: {calories: 45, sugar_g: 8.4, caffeine_mg: 0, protein_g: 0.7}},
      ],
    },
    {
      id: 'sports_drink', category: 'sodas', unit_kind: 'liquid', icon: 'water', name: 'Sports Drink', defaultSize: 'bottle',
      variants: [
        {id: 'regular', label: 'Regular', per100: {calories: 24, sugar_g: 6.0, caffeine_mg: 0, protein_g: 0}},
        {id: 'zero', label: 'Zero Sugar', per100: {calories: 0, sugar_g: 0, caffeine_mg: 0, protein_g: 0}},
      ],
    },

    // --- COFFEE, TEA & ENERGY ---
    {
      id: 'cold_brew', category: 'coffee', unit_kind: 'liquid', icon: 'coffee', name: 'Cold Brew Coffee', defaultSize: 'glass',
      variants: [
        {id: 'black', label: 'Black', per100: {calories: 4, sugar_g: 0, caffeine_mg: 52, protein_g: 0.2}},
        {id: 'sweet_cream', label: 'Sweet Cream', per100: {calories: 46, sugar_g: 5.5, caffeine_mg: 48, protein_g: 0.8}},
      ],
    },
    {
      id: 'americano', category: 'coffee', unit_kind: 'liquid', icon: 'coffee', name: 'Americano', defaultSize: 'sleek_can',
      variants: [
        {id: 'black', label: 'Black', per100: {calories: 4, sugar_g: 0, caffeine_mg: 45, protein_g: 0.1}},
        {id: 'decaf', label: 'Decaf', per100: {calories: 3, sugar_g: 0, caffeine_mg: 2, protein_g: 0.1}},
      ],
    },
    {
      id: 'latte', category: 'coffee', unit_kind: 'liquid', icon: 'coffee', name: 'Latte', defaultSize: 'sleek_can',
      variants: [
        {id: 'whole', label: 'Whole Milk', per100: {calories: 52, sugar_g: 4.5, caffeine_mg: 38, protein_g: 2.8}},
        {id: 'oat', label: 'Oat Milk', per100: {calories: 46, sugar_g: 3.4, caffeine_mg: 38, protein_g: 1.0}},
        {id: 'vanilla', label: 'Vanilla', per100: {calories: 68, sugar_g: 8.6, caffeine_mg: 36, protein_g: 2.4}},
      ],
    },
    {
      id: 'matcha_tea', category: 'coffee', unit_kind: 'liquid', icon: 'tea', name: 'Matcha / Green Tea', defaultSize: 'glass',
      variants: [
        {id: 'unsweetened', label: 'Plain Green Tea', per100: {calories: 1, sugar_g: 0, caffeine_mg: 14, protein_g: 0}},
        {id: 'matcha_latte', label: 'Matcha Latte', per100: {calories: 56, sugar_g: 6.2, caffeine_mg: 24, protein_g: 2.4}},
      ],
    },
    {
      id: 'red_bull', category: 'coffee', unit_kind: 'liquid', icon: 'energy', name: 'Red Bull', defaultSize: 'mini_can',
      variants: [
        {id: 'original', label: 'Original', per100: {calories: 45, sugar_g: 11.0, caffeine_mg: 32, protein_g: 0}},
        {id: 'sugarfree', label: 'Sugarfree', per100: {calories: 3, sugar_g: 0, caffeine_mg: 32, protein_g: 0}},
      ],
    },
    {
      id: 'celsius', category: 'coffee', unit_kind: 'liquid', icon: 'energy', name: 'Celsius / Monster Zero', defaultSize: 'us_can',
      variants: [
        {id: 'celsius', label: 'Celsius (200mg/can)', per100: {calories: 3, sugar_g: 0, caffeine_mg: 56.3, protein_g: 0}},
        {id: 'monster_zero', label: 'Monster Zero Ultra', per100: {calories: 2, sugar_g: 0, caffeine_mg: 31.7, protein_g: 0}},
      ],
    },

    // --- SNACKS & SWEETS (Solids in g + visual anchors) ---
    {
      id: 'protein_bar', category: 'snacks', unit_kind: 'solid', icon: 'protein', name: 'Protein / Oat Bar',
      sizes: [{id: 'half', label: 'Half Bar', g: 25}, {id: 'one', label: '1 Bar', g: 55}, {id: 'two', label: '2 Bars', g: 110}],
      variants: [
        {id: 'protein', label: 'Protein Bar', per100: {calories: 365, sugar_g: 5.5, caffeine_mg: 0, protein_g: 36}},
        {id: 'oat', label: 'Oat Granola Bar', per100: {calories: 400, sugar_g: 15.5, caffeine_mg: 0, protein_g: 8}},
      ],
    },
    {
      id: 'chips', category: 'snacks', unit_kind: 'solid', icon: 'snack', name: 'Potato Chips / Crackers',
      sizes: [{id: 'handful', label: 'Handful', g: 28}, {id: 'bag', label: 'Snack Bag', g: 50}, {id: 'share', label: 'Share Bowl', g: 100}],
      variants: [
        {id: 'classic', label: 'Classic Salted', per100: {calories: 535, sugar_g: 0.6, caffeine_mg: 0, protein_g: 6.5}},
        {id: 'baked', label: 'Baked / Light', per100: {calories: 425, sugar_g: 4.0, caffeine_mg: 0, protein_g: 6.0}},
      ],
    },
    {
      id: 'chocolate', category: 'snacks', unit_kind: 'solid', icon: 'snack', name: 'Chocolate',
      sizes: [{id: 'squares', label: '2 Squares', g: 20}, {id: 'bar', label: 'Half Bar', g: 45}, {id: 'full', label: 'Full Bar', g: 90}],
      variants: [
        {id: 'dark', label: 'Dark 70%', per100: {calories: 598, sugar_g: 24, caffeine_mg: 80, protein_g: 7.8}},
        {id: 'milk', label: 'Milk Chocolate', per100: {calories: 535, sugar_g: 51, caffeine_mg: 20, protein_g: 7.6}},
      ],
    },
    {
      id: 'greek_yogurt', category: 'snacks', unit_kind: 'solid', icon: 'milk', name: 'Greek Yogurt',
      sizes: [{id: 'cup', label: '1 Cup', g: 150}, {id: 'bowl', label: 'Large Bowl', g: 250}],
      variants: [
        {id: 'plain', label: 'Plain / Unsweetened', per100: {calories: 62, sugar_g: 3.6, caffeine_mg: 0, protein_g: 10.0}},
        {id: 'flavored', label: 'Honey / Fruit', per100: {calories: 98, sugar_g: 11.5, caffeine_mg: 0, protein_g: 8.5}},
      ],
    },
    {
      id: 'nuts', category: 'snacks', unit_kind: 'solid', icon: 'snack', name: 'Mixed Nuts',
      sizes: [{id: 'small', label: 'Small Handful', g: 28}, {id: 'large', label: 'Generous Handful', g: 56}],
      variants: [
        {id: 'roasted', label: 'Roasted Unsalted', per100: {calories: 607, sugar_g: 4.2, caffeine_mg: 0, protein_g: 20.0}},
      ],
    },
    {
      id: 'fruit', category: 'snacks', unit_kind: 'solid', icon: 'fruit', name: 'Fresh Fruit',
      sizes: [{id: 'small', label: '1 Small', g: 110}, {id: 'medium', label: '1 Medium', g: 160}, {id: 'bowl', label: 'Fruit Bowl', g: 250}],
      variants: [
        {id: 'banana', label: 'Banana', per100: {calories: 89, sugar_g: 12.2, caffeine_mg: 0, protein_g: 1.1}},
        {id: 'apple', label: 'Apple / Berries', per100: {calories: 52, sugar_g: 10.0, caffeine_mg: 0, protein_g: 0.4}},
      ],
    },

    // --- MEALS & REAL FOOD (Solids in g + visual plate/bowl anchors) ---
    {
      id: 'rice_bowl', category: 'meals', unit_kind: 'solid', icon: 'meal', name: 'Rice & Protein Bowl',
      sizes: [{id: 'small', label: 'Small Bowl', g: 260}, {id: 'regular', label: 'Regular Bowl', g: 400}, {id: 'large', label: 'Large Bowl', g: 560}],
      variants: [
        {id: 'chicken', label: 'Chicken & Rice', per100: {calories: 155, sugar_g: 1.8, caffeine_mg: 0, protein_g: 11.5}},
        {id: 'beef', label: 'Beef Teriyaki', per100: {calories: 185, sugar_g: 4.5, caffeine_mg: 0, protein_g: 10.5}},
        {id: 'tofu', label: 'Tofu Veggie', per100: {calories: 132, sugar_g: 2.4, caffeine_mg: 0, protein_g: 7.5}},
      ],
    },
    {
      id: 'ramen', category: 'meals', unit_kind: 'solid', icon: 'meal', name: 'Noodles / Ramen',
      sizes: [{id: 'half', label: 'Light Bowl', g: 320}, {id: 'regular', label: '1 Bowl', g: 480}, {id: 'large', label: 'Large + Egg', g: 620}],
      variants: [
        {id: 'shoyu', label: 'Shoyu / Clear', per100: {calories: 118, sugar_g: 1.5, caffeine_mg: 0, protein_g: 5.2}},
        {id: 'tonkotsu', label: 'Tonkotsu / Rich', per100: {calories: 152, sugar_g: 1.8, caffeine_mg: 0, protein_g: 6.4}},
      ],
    },
    {
      id: 'pizza', category: 'meals', unit_kind: 'solid', icon: 'meal', name: 'Pizza',
      sizes: [{id: 'one', label: '1 Slice', g: 115}, {id: 'two', label: '2 Slices', g: 230}, {id: 'three', label: '3 Slices', g: 345}],
      variants: [
        {id: 'cheese', label: 'Cheese', per100: {calories: 266, sugar_g: 3.6, caffeine_mg: 0, protein_g: 11.4}},
        {id: 'pepperoni', label: 'Pepperoni', per100: {calories: 298, sugar_g: 3.8, caffeine_mg: 0, protein_g: 12.6}},
      ],
    },
    {
      id: 'burger', category: 'meals', unit_kind: 'solid', icon: 'meal', name: 'Burger / Sandwich',
      sizes: [{id: 'single', label: '1 Sandwich / Single', g: 210}, {id: 'double', label: 'Double / Hearty', g: 310}],
      variants: [
        {id: 'burger', label: 'Beef Burger', per100: {calories: 254, sugar_g: 4.8, caffeine_mg: 0, protein_g: 13.5}},
        {id: 'chicken', label: 'Turkey / Chicken Wrap', per100: {calories: 195, sugar_g: 2.8, caffeine_mg: 0, protein_g: 14.0}},
      ],
    },
    {
      id: 'salad', category: 'meals', unit_kind: 'solid', icon: 'meal', name: 'Protein Salad',
      sizes: [{id: 'side', label: 'Side Salad', g: 160}, {id: 'meal', label: 'Meal Salad', g: 320}],
      variants: [
        {id: 'light', label: 'Grilled Chicken · Light', per100: {calories: 105, sugar_g: 2.2, caffeine_mg: 0, protein_g: 10.5}},
        {id: 'caesar', label: 'Caesar', per100: {calories: 165, sugar_g: 2.0, caffeine_mg: 0, protein_g: 9.2}},
      ],
    },
    {
      id: 'eggs_toast', category: 'meals', unit_kind: 'solid', icon: 'meal', name: 'Eggs & Toast / Breakfast',
      sizes: [{id: 'light', label: '2 Eggs + 1 Toast', g: 160}, {id: 'full', label: '3 Eggs + 2 Toast', g: 250}],
      variants: [
        {id: 'classic', label: 'Classic', per100: {calories: 196, sugar_g: 2.4, caffeine_mg: 0, protein_g: 11.2}},
      ],
    },
    {
      id: 'sushi', category: 'meals', unit_kind: 'solid', icon: 'meal', name: 'Sushi / Sashimi',
      sizes: [{id: 'six', label: '6 Pieces', g: 180}, {id: 'eight', label: '8 Pieces', g: 240}, {id: 'twelve', label: '12 Pieces', g: 360}],
      variants: [
        {id: 'salmon', label: 'Salmon / Tuna Roll', per100: {calories: 155, sugar_g: 2.8, caffeine_mg: 0, protein_g: 9.5}},
        {id: 'spicy', label: 'Spicy Mayo Roll', per100: {calories: 195, sugar_g: 3.5, caffeine_mg: 0, protein_g: 8.5}},
      ],
    },
  ];

  function computeMacros(item, variantId, amount) {
    const variant = item.variants.find(v => v.id === variantId) || item.variants[0];
    const factor = Math.max(0, Number(amount || 0)) / 100;
    const p = variant.per100;
    return {
      calories: Math.round(p.calories * factor),
      sugar_g: Math.round(p.sugar_g * factor * 10) / 10,
      caffeine_mg: Math.round(p.caffeine_mg * factor * 10) / 10,
      protein_g: Math.round(p.protein_g * factor * 10) / 10,
    };
  }

  const api = {LIQUID_SIZES, DEFAULT_SOLID_SIZES, ITEMS, computeMacros};
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.PantryCatalog = api;
})(globalThis);
