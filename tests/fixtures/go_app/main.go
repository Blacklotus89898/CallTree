package main

import "example.com/app/internal/store"

func main() {
	s := store.New()
	s.Save()
	run()
}

func run() {}
