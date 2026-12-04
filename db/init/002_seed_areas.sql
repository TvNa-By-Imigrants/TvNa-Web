INSERT INTO tvna.areas (district, district_km) VALUES
    ('Boeng Keng Kang', 'បឹងកេងកង'),
    ('Chamkar Mon', 'ចំការមន'),
    ('Chbar Ampov', 'ច្បារអំពៅ'),
    ('Chrouy Changvar', 'ជ្រោយចង្វារ'),
    ('Dangkao', 'ដង្កោ'),
    ('Daun Penh', 'ដូនពេញ'),
    ('Kamboul', 'កំបូល'),
    ('Mean Chey', 'មានជ័យ'),
    ('Pou Senchey', 'ពោធិ៍សែនជ័យ'),
    ('Prampi Makara', 'ប្រាំពីរមករា'),
    ('Prek Pnov', 'ព្រែកព្នៅ'),
    ('Russey Keo', 'ឫស្សីកែវ'),
    ('Sen Sok', 'សែនសុខ'),
    ('Tuol Kouk', 'ទួលគោក')
ON CONFLICT (district) DO UPDATE SET district_km = EXCLUDED.district_km;
