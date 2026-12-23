package store

type Store struct{}

func New() *Store {
	return &Store{}
}

func (s *Store) Save() {
	s.flush()
}

func (s *Store) flush() {}
